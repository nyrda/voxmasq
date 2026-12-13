#include "engine.h"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <thread>

#include "llama.h"
#include "mtmd.h"

namespace qasr {
namespace {

// Qwen3-ASR chat template around the audio, as token IDs of its Qwen2 tokenizer:
// <|im_start|>system\n PROMPT <|im_end|>\n<|im_start|>user\n<|audio_start|> AUDIO
// <|audio_end|><|im_end|>\n<|im_start|>assistant\n, then "language X<asr_text>TEXT".
constexpr int kEndOfText = 151643;
constexpr int kImEnd = 151645;
constexpr int kAsrText = 151704;
const std::vector<int> kPrefixHead = {151644, 8948, 198};
const std::vector<int> kPrefixTail = {151645, 198, 151644, 872, 198, 151669};
const std::vector<int> kSuffix = {151670, 151645, 198, 151644, 77091, 198};

constexpr int kHop = 160;
constexpr int kChunkSamples = 100 * kHop;   // one encoder conv chunk: 1 s, 13 tokens
constexpr int kTokensPerChunk = 13;
constexpr int kWindowSamples = 800 * kHop;  // one encoder attention window: 8 s
// Longest step: one window. Up to it, a step takes all audio that arrived meanwhile.
constexpr int kMaxStepSamples = kWindowSamples;
// New tokens a step may generate: the base budget plus this many per extra second.
constexpr int kNewTokensPerSecond = 16;

// Streaming limits from qwen-asr: about 32 s of audio and 150 prefix tokens keep
// each step bounded; the rest detects and recovers from degenerate decoding.
constexpr size_t kMaxWindows = 4;
constexpr int kMaxPrefixTokens = 150;
constexpr int kMaxRepeatRun = 12;
constexpr int kOverlapMax = 48;
constexpr int kOverlapMin = 4;
constexpr int kDegenMaxPeriod = 6;
constexpr int kDegenMinRepeats = 4;
constexpr int kStaleChunks = 4;
constexpr int kResetCarry = 24;

double now() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

void log_errors(ggml_log_level level, const char *text, void *) {
    if (level == GGML_LOG_LEVEL_ERROR) fputs(text, stderr);
}

// The most repetitions of one block of up to `max_period` tokens at the end.
int tail_repeats(const int *tokens, int n, int max_period, int *period) {
    *period = 0;
    int best = 1;
    for (int p = 1; p <= std::min(n / 2, max_period); p++) {
        int reps = 1;
        while ((reps + 1) * p <= n &&
               std::equal(tokens + n - (reps + 1) * p, tokens + n - reps * p, tokens + n - reps * p))
            reps++;
        if (reps > best) {
            best = reps;
            *period = p;
        }
    }
    return best;
}

}  // namespace

void LiveAudio::append(const float *samples, size_t count) {
    std::lock_guard<std::mutex> lock(mutex_);
    pending_.insert(pending_.end(), samples, samples + count);
    cond_.notify_one();
}

void LiveAudio::finish() {
    std::lock_guard<std::mutex> lock(mutex_);
    eof_ = true;
    cond_.notify_one();
}

bool LiveAudio::wait(int64_t want, std::vector<float> &out) {
    std::unique_lock<std::mutex> lock(mutex_);
    cond_.wait(lock, [&] { return eof_ || taken_ + (int64_t)pending_.size() >= want; });
    out.insert(out.end(), pending_.begin(), pending_.end());
    taken_ += (int64_t)pending_.size();
    pending_.clear();
    return eof_;
}

Engine::Engine(const Options &options) : options_(options) {
    if (!options_.trace) {
        llama_log_set(log_errors, nullptr);
        mtmd_log_set(log_errors, nullptr);
    }
    if (options_.chunk_sec < 1.0f || options_.chunk_sec != (int)options_.chunk_sec)
        throw std::runtime_error("chunk length must be whole seconds");
    llama_backend_init();
    if (options_.threads <= 0) options_.threads = std::max(1u, std::thread::hardware_concurrency() / 2);

    llama_model_params model_params = llama_model_default_params();
    bool cpu = options_.device && ggml_backend_dev_type(options_.device) == GGML_BACKEND_DEVICE_TYPE_CPU;
    model_params.n_gpu_layers = cpu ? 0 : 999;
    // One device for everything: otherwise llama.cpp splits the layers across
    // every discrete GPU, and the encoder picks its own. On the CPU, the empty
    // list keeps every layer and buffer off the GPUs.
    ggml_backend_dev_t devices[] = {cpu ? nullptr : options_.device, nullptr};
    if (options_.device) model_params.devices = devices;
#ifdef __APPLE__
    // Unified memory: Metal uses the mapped file in place, so mapping avoids a copy.
    model_params.load_mode = LLAMA_LOAD_MODE_MMAP;
#else
    // Read rather than map the file, so RAM holds only what stays on the host.
    model_params.load_mode = LLAMA_LOAD_MODE_NONE;
#endif
    model_ = llama_model_load_from_file(options_.model.c_str(), model_params);
    if (!model_) throw std::runtime_error("cannot load " + options_.model);
    vocab_ = llama_model_get_vocab(model_);
    n_vocab_ = llama_vocab_n_tokens(vocab_);
    n_embd_ = llama_model_n_embd_inp(model_);

    create_context(0);

    mtmd_context_params mtmd_params = mtmd_context_params_default();
    mtmd_params.use_gpu = !cpu;
    mtmd_params.device = options_.device;
    mtmd_params.print_timings = false;
    // mtmd's warmup reserves encoder buffers for 30 s of audio; windows are 8 s,
    // and the worker's own warmup on one window sizes them.
    mtmd_params.warmup = false;
    mtmd_params.n_threads = options_.threads;
    if (!options_.flash_attn) mtmd_params.flash_attn_type = LLAMA_FLASH_ATTN_TYPE_DISABLED;
    mtmd_ = mtmd_init_from_file(options_.mmproj.c_str(), model_, mtmd_params);
    if (!mtmd_) throw std::runtime_error("cannot load " + options_.mmproj);
    if (!mtmd_support_audio(mtmd_)) throw std::runtime_error(options_.mmproj + " has no audio encoder");
    mrope_ = mtmd_decode_use_mrope(mtmd_);

    std::vector<int> marker(4);
    int n = llama_tokenize(vocab_, "<asr_text>", 10, marker.data(), (int)marker.size(), false, true);
    if (n != 1 || marker[0] != kAsrText) throw std::runtime_error("unexpected Qwen3-ASR tokenizer");
}

Engine::~Engine() {
    if (mtmd_) mtmd_free(mtmd_);
    if (batch_) llama_batch_ext_free(batch_);
    if (ctx_) llama_free(ctx_);
    if (model_) llama_model_free(model_);
    llama_backend_free();
}

// Positions one chunk can use besides the prompt: the template, the cached windows
// and the partial one, the text prefix and the new tokens.
int Engine::context_bound() const {
    return (int)(kPrefixHead.size() + kPrefixTail.size() + kSuffix.size()) +
           (int)kMaxWindows * (kWindowSamples / kChunkSamples) * kTokensPerChunk +
           (kWindowSamples / kChunkSamples - 1) * kTokensPerChunk + kMaxPrefixTokens + options_.max_new_tokens +
           (kMaxStepSamples / kSampleRate - 1) * kNewTokensPerSecond;
}

// Sizes the KV cache for `prompt_tokens` hint tokens, in steps of 128 positions.
void Engine::create_context(size_t prompt_tokens) {
    int n_ctx = options_.n_ctx > 0 ? options_.n_ctx : (context_bound() + (int)prompt_tokens + 127) / 128 * 128;
    if (ctx_) {
        if ((int)llama_n_ctx(ctx_) >= n_ctx) return;
        if (batch_) {
            llama_batch_ext_free(batch_);
            batch_ = nullptr;
        }
        llama_free(ctx_);
        ctx_ = nullptr;
        fed_.clear();
    }
    llama_context_params ctx_params = llama_context_default_params();
    ctx_params.n_ctx = n_ctx;
    ctx_params.n_batch = n_ctx;
    if (options_.n_ubatch > 0) ctx_params.n_ubatch = options_.n_ubatch;
    ctx_params.n_seq_max = 1;
    ctx_params.n_threads = ctx_params.n_threads_batch = options_.threads;
    ctx_params.no_perf = true;
    if (!options_.flash_attn) ctx_params.flash_attn_type = LLAMA_FLASH_ATTN_TYPE_DISABLED;
    ctx_ = llama_init_from_model(model_, ctx_params);
    if (!ctx_) throw std::runtime_error("cannot create the decoder context");
    batch_ = llama_batch_ext_init(ctx_);
    if (!batch_) throw std::runtime_error("cannot create the decoder batch");
}

void Engine::set_prompt(const std::string &prompt) {
    prompt_tokens_ = tokenize(prompt);
    // A longer hint list grows the context once; it never shrinks again.
    create_context(prompt_tokens_.size());
}

std::vector<int> Engine::tokenize(const std::string &text) const {
    std::vector<int> tokens(text.size() + 8);
    int n = llama_tokenize(vocab_, text.data(), (int)text.size(), tokens.data(), (int)tokens.size(), false,
                           false);
    if (n < 0) {
        tokens.resize(-n);
        n = llama_tokenize(vocab_, text.data(), (int)text.size(), tokens.data(), (int)tokens.size(), false,
                           false);
    }
    tokens.resize(std::max(n, 0));
    return tokens;
}

std::string Engine::piece(int token) const {
    char buffer[64];
    int n = llama_token_to_piece(vocab_, token, buffer, sizeof(buffer), 0, false);
    if (n >= 0) return std::string(buffer, n);
    std::string text(-n, '\0');
    n = llama_token_to_piece(vocab_, token, text.data(), (int)text.size(), 0, false);
    text.resize(std::max(n, 0));
    return text;
}

// Encodes whole seconds of audio within one attention window. llama.cpp computes
// count / 160 + 1 mel frames and zero-pads a partial conv chunk, so passing one
// sample less gives exactly the count / 160 frames that qwen-asr encodes.
Engine::Window Engine::encode(const float *samples, size_t count) {
    if (count == 0 || count % kChunkSamples || count > (size_t)kWindowSamples)
        throw std::runtime_error("encoder input must be whole seconds within one window");
    mtmd_bitmap *bitmap = mtmd_bitmap_init_from_audio(count - 1, samples);
    mtmd_input_chunks *chunks = mtmd_input_chunks_init();
    const char *marker = mtmd_default_marker();
    mtmd_input_text text = {marker, strlen(marker), false, true};
    const mtmd_bitmap *bitmaps[] = {bitmap};
    Window window;
    int32_t status = mtmd_tokenize(mtmd_, chunks, &text, bitmaps, 1);
    for (size_t i = 0; status == 0 && i < mtmd_input_chunks_size(chunks); i++) {
        const mtmd_input_chunk *chunk = mtmd_input_chunks_get(chunks, i);
        if (mtmd_input_chunk_get_type(chunk) != MTMD_INPUT_CHUNK_TYPE_AUDIO) continue;
        if (window.n_tokens || mtmd_encode_chunk(mtmd_, chunk) != 0) {
            status = -1;
            break;
        }
        window.n_tokens = (int)mtmd_input_chunk_get_n_tokens(chunk);
        const float *embd = mtmd_get_output_embd(mtmd_);
        window.embd.assign(embd, embd + (size_t)window.n_tokens * n_embd_);
    }
    mtmd_input_chunks_free(chunks);
    mtmd_bitmap_free(bitmap);
    if (status != 0 || window.n_tokens != (int)(count / kChunkSamples) * kTokensPerChunk)
        throw std::runtime_error("audio encoding failed");
    window.uid = next_uid_++;
    return window;
}

// Feeds items [begin, end) at their positions, mixing audio rows and text tokens in one batch.
void Engine::process(const std::vector<Item> &items, size_t begin, size_t end, bool logits,
                     const std::vector<const Window *> &audio) {
    // Feed a long leading text-only prefix separately so llama_batch_ext does not allocate
    // dense float embeddings for thousands of vocabulary prompt tokens.
    if (!audio.empty()) {
        size_t text_end = begin;
        while (text_end < end && items[text_end].first < 0) text_end++;
        if (text_end < end && text_end - begin >= 128) {
            process(items, begin, text_end, false, {});
            begin = text_end;
        }
    }
    const size_t max_batch = llama_n_batch(ctx_);
    while (begin < end) {
        const size_t stop = std::min(end, begin + max_batch);
        llama_batch_ext_clear(batch_);
        for (size_t i = begin; i < stop; i++) {
            int32_t index;
            if (items[i].first < 0) {
                index = llama_batch_ext_add_token(batch_, 0, (llama_token)items[i].second);
            } else {
                auto window = std::find_if(audio.begin(), audio.end(),
                                           [&](const Window *w) { return w->uid == items[i].first; });
                const float *row = (*window)->embd.data() + (size_t)items[i].second * n_embd_;
                index = llama_batch_ext_add_embd(batch_, 0, llama_embd{row, 1, (size_t)n_embd_});
            }
            // Audio rows on an M-RoPE decoder take the same position in every section.
            llama_pos pos[4] = {(llama_pos)i, (llama_pos)i, (llama_pos)i, (llama_pos)i};
            llama_batch_ext_set_pos(batch_, index, pos);
            if (logits && i + 1 == end) llama_batch_ext_set_output_logits(batch_, index, true);
        }
        int status = llama_process(ctx_, LLAMA_PROCESS_TYPE_DECODE, batch_);
        if (status != 0) {
            throw std::runtime_error("decoder failed: " + std::to_string(status));
        }
        begin = stop;
    }
}

// Prefills the sequence, keeping the cached positions it shares with the last one,
// and returns the first generated token.
int Engine::decode(const std::vector<Item> &items, const std::vector<const Window *> &audio) {
    size_t keep = 0;
    while (keep < fed_.size() && keep + 1 < items.size() && fed_[keep] == items[keep]) keep++;
    if (!llama_memory_seq_rm(llama_get_memory(ctx_), 0, (llama_pos)keep, -1)) {
        llama_memory_clear(llama_get_memory(ctx_), true);
        keep = 0;
    }
    reused_ = keep;
    process(items, keep, items.size(), true, audio);
    fed_ = items;
    return argmax();
}

int Engine::feed_token(int token) {
    const size_t pos = fed_.size();
    fed_.push_back({-1, token});
    try {
        process(fed_, pos, fed_.size(), true, {});
    } catch (...) {
        fed_.pop_back();
        throw;
    }
    return argmax();
}

int Engine::argmax() const {
    const float *logits = llama_get_logits_ith(ctx_, -1);
    return (int)(std::max_element(logits, logits + n_vocab_) - logits);
}

std::string Engine::stream(LiveAudio &audio, const std::function<void(const std::string &)> &on_partial) {
    const int64_t min_step = (int64_t)options_.chunk_sec * kSampleRate;
    compute_seconds_ = 0;

    std::vector<float> local;  // audio from sample `base` on
    int64_t base = 0, cursor = 0, next_window = 0;
    bool eof = false;
    std::vector<Window> windows;
    // Raw decoded history ("language X<asr_text>TEXT"), the committed candidate
    // and the text tokens already emitted.
    std::vector<int> raw, stable, emitted;
    std::string result;
    int stagnant = 0;
    int64_t last_cursor = -1;
    bool last_eof_ready = false;

    auto commit_candidate = [&](const int *candidate, int candidate_len, int n_text) {
        int lcp = 0;
        while (lcp < (int)stable.size() && lcp < candidate_len && stable[lcp] == candidate[lcp]) lcp++;
        // Skip a restart that repeats the end of the emitted text.
        int emit_start = lcp;
        if (emit_start < candidate_len && !emitted.empty()) {
            int max_overlap = std::min({candidate_len - emit_start, (int)emitted.size(), kOverlapMax});
            for (int k = max_overlap; k >= kOverlapMin; k--) {
                if (std::equal(emitted.end() - k, emitted.end(), candidate + emit_start)) {
                    emit_start += k;
                    break;
                }
            }
        }
        // A step that decodes fewer tokens than it rolled back leaves a candidate
        // that ends inside the committed text. Keeping the committed text, where
        // qwen-asr shrinks it, stops the next step from emitting that end again.
        if (lcp < candidate_len || candidate_len >= (int)stable.size()) {
            for (int i = emit_start; i < candidate_len; i++) {
                result += piece(candidate[i]);
                emitted.push_back(candidate[i]);
            }
            stable.assign(candidate, candidate + candidate_len);
        }

        // The draft continues after the committed text the candidate agrees with.
        int shown = candidate_len;
        while (shown < (int)stable.size() && shown < n_text && stable[shown] == candidate[shown]) shown++;
        std::string hypothesis = result;
        for (int i = shown; i < n_text; i++) hypothesis += piece(candidate[i]);
        on_partial(hypothesis);
    };

    auto reanchor = [&](int64_t window_start) {
        // Continue from a short committed tail instead of the whole history.
        size_t carry = std::min(emitted.size(), (size_t)kResetCarry);
        stable.assign(emitted.end() - carry, emitted.end());
        raw = {kAsrText};
        raw.insert(raw.end(), stable.begin(), stable.end());
        windows.clear();
        next_window = window_start;
    };

    for (int chunk_idx = 0; cursor < base + (int64_t)local.size() || !eof; chunk_idx++) {
        eof = audio.wait(cursor + min_step, local);
        const double started = now();
        const int64_t total = base + (int64_t)local.size();
        // If the previous chunk already encoded all audio through EOF and finished
        // cleanly at EOS without repeat-dropping, commit its rolled-back tail directly.
        if (eof && cursor >= total && last_eof_ready && last_cursor == cursor) {
            auto marker = std::find(raw.begin(), raw.end(), kAsrText);
            const size_t text_start = marker == raw.end() ? 0 : marker - raw.begin() + 1;
            const int n_text = (int)(raw.size() - text_start);
            commit_candidate(raw.data() + text_start, n_text, n_text);
            const double elapsed = now() - started;
            compute_seconds_ += elapsed;
            if (options_.trace) {
                fprintf(stderr,
                        "{\"chunk\":%d,\"audio\":%.2f,\"step_sec\":0,\"final\":true,\"encode_ms\":0.0,\"prefill\":0,"
                        "\"reused\":%zu,\"prefill_ms\":0.0,\"generated\":0,\"decode_ms\":0.0,\"ms\":%.1f}\n",
                        chunk_idx, cursor / (double)kSampleRate, fed_.size(), elapsed * 1e3);
            }
            break;
        }
        last_eof_ready = false;
        // Take every whole second that arrived while the last step ran. A fast GPU
        // finds one second waiting and updates every second; on a slow one, audio
        // piles up during each step, so steps grow until one fits in the audio it
        // consumes, which keeps the stream real-time without any setting.
        const int64_t step = std::clamp((total - cursor) / kChunkSamples * kChunkSamples, min_step,
                                        (int64_t)kMaxStepSamples);
        const int max_new = options_.max_new_tokens + (int)(step / kSampleRate - 1) * kNewTokensPerSecond;
        cursor = std::min(cursor + step, total);
        const bool is_final = eof && cursor >= total;
        const int64_t full_end = cursor / kWindowSamples * kWindowSamples;

        // Completed attention windows are encoded once; the partial one every chunk.
        while (next_window < full_end) {
            windows.push_back(encode(local.data() + (next_window - base), kWindowSamples));
            next_window += kWindowSamples;
        }
        Window partial;
        if (full_end < cursor) {
            // Only the last chunk can end mid-second; silence pads it.
            std::vector<float> span(local.begin() + (full_end - base), local.begin() + (cursor - base));
            span.resize((span.size() + kChunkSamples - 1) / kChunkSamples * kChunkSamples, 0.0f);
            partial = encode(span.data(), span.size());
        }
        while (windows.size() > kMaxWindows) windows.erase(windows.begin());
        if (full_end > base) {
            local.erase(local.begin(), local.begin() + (full_end - base));
            base = full_end;
        }
        const double encoded = now();

        std::vector<const Window *> parts;
        for (const Window &w : windows) parts.push_back(&w);
        if (partial.n_tokens) parts.push_back(&partial);
        if (parts.empty()) {
            compute_seconds_ += now() - started;
            continue;
        }

        // Prefix rollback: after the cold start, condition on the decoded text
        // without its last tokens, which this chunk may still change.
        size_t n_prefix_full = 0, n_prefix = 0, prefix_offset = 0;
        if (chunk_idx >= options_.unfixed_chunks && !raw.empty()) {
            n_prefix_full = raw.size() > (size_t)options_.rollback ? raw.size() - options_.rollback : 0;
            n_prefix = std::min(n_prefix_full, (size_t)kMaxPrefixTokens);
            prefix_offset = n_prefix_full - n_prefix;
        }

        std::vector<Item> items;
        for (int t : kPrefixHead) items.push_back({-1, t});
        for (int t : prompt_tokens_) items.push_back({-1, t});
        for (int t : kPrefixTail) items.push_back({-1, t});
        for (const Window *w : parts)
            for (int r = 0; r < w->n_tokens; r++) items.push_back({w->uid, r});
        for (int t : kSuffix) items.push_back({-1, t});
        for (size_t i = 0; i < n_prefix; i++) items.push_back({-1, raw[prefix_offset + i]});

        if (items.size() + max_new > llama_n_ctx(ctx_))
            throw std::runtime_error("decoder context too small: " + std::to_string(items.size()) + " positions");
        int token = decode(items, parts);
        const double prefilled = now();
        std::vector<int> generated;
        int n_generated = 0;
        while (n_generated < max_new) {
            n_generated++;
            if (token == kEndOfText || token == kImEnd) break;
            generated.push_back(token);
            if (n_generated < max_new) token = feed_token(token);
        }
        const double decoded = now();

        // Drop runs of one token beyond kMaxRepeatRun, counting the prefix tail.
        int dropped = 0;
        {
            int prev = -1, run = 0;
            if (n_prefix_full > 0) {
                prev = raw[n_prefix_full - 1];
                run = 1;
                for (size_t j = n_prefix_full - 1; j-- > 0 && raw[j] == prev && run < kMaxRepeatRun;) run++;
            }
            std::vector<int> kept;
            for (int t : generated) {
                if (t == prev) {
                    if (++run > kMaxRepeatRun) {
                        dropped++;
                        continue;
                    }
                } else {
                    prev = t;
                    run = 1;
                }
                kept.push_back(t);
            }
            generated.swap(kept);
        }
        raw.resize(n_prefix_full);
        raw.insert(raw.end(), generated.begin(), generated.end());

        auto marker = std::find(raw.begin(), raw.end(), kAsrText);
        const size_t text_start = marker == raw.end() ? 0 : marker - raw.begin() + 1;
        const int n_text = (int)(raw.size() - text_start);
        const int *candidate = raw.data() + text_start;

        // Commit all text at the end, nothing during the cold start, and otherwise
        // all but the last `rollback` tokens, or all but one for short text.
        int candidate_len = 0;
        if (is_final) {
            candidate_len = n_text;
        } else if (chunk_idx >= options_.unfixed_chunks) {
            candidate_len = n_text - options_.rollback;
            if (candidate_len <= 0 && n_text > 0) candidate_len = n_text - 1;
            candidate_len = std::max(candidate_len, 0);
        }

        int period = 0;
        const int reps = tail_repeats(candidate, candidate_len, kDegenMaxPeriod, &period);
        const int advance = candidate_len - (int)stable.size();
        stagnant = !is_final && n_generated >= max_new && advance <= 1 ? stagnant + 1 : 0;
        const char *reset = nullptr;
        // The final chunk always commits: a reset there would discard its text.
        if (!is_final && ((period > 0 && reps >= kDegenMinRepeats) || stagnant >= kStaleChunks || dropped >= 8)) {
            reanchor(full_end);
            stagnant = 0;
            reset = "recovery";
        } else {
            commit_candidate(candidate, candidate_len, n_text);

            if (!is_final && options_.reset_interval > 0 && chunk_idx >= options_.unfixed_chunks &&
                (chunk_idx + 1) % options_.reset_interval == 0) {
                reanchor(full_end);
                reset = "periodic";
            }
        }
        last_cursor = cursor;
        last_eof_ready = !is_final && !reset && dropped == 0 && (token == kEndOfText || token == kImEnd);

        const double finished = now();
        compute_seconds_ += finished - started;
        if (options_.trace) {
            fprintf(stderr,
                    "{\"chunk\":%d,\"audio\":%.2f,\"step_sec\":%d,\"final\":%s,\"encode_ms\":%.1f,\"prefill\":%zu,"
                    "\"reused\":%zu,\"prefill_ms\":%.1f,\"generated\":%d,\"decode_ms\":%.1f,\"ms\":%.1f%s%s%s}\n",
                    chunk_idx, cursor / (double)kSampleRate, (int)(step / kSampleRate), is_final ? "true" : "false",
                    (encoded - started) * 1e3, items.size() - reused_, reused_, (prefilled - encoded) * 1e3,
                    n_generated, (decoded - prefilled) * 1e3, (finished - started) * 1e3,
                    reset ? ",\"reset\":\"" : "", reset ? reset : "", reset ? "\"" : "");
        }
    }

    const size_t first = result.find_first_not_of(" \t\r\n");
    const size_t last = result.find_last_not_of(" \t\r\n");
    return first == std::string::npos ? std::string() : result.substr(first, last - first + 1);
}

}  // namespace qasr
