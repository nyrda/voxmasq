// Streaming Qwen3-ASR on llama.cpp: the audio encoder runs through libmtmd, the
// decoder through libllama, and the streaming policy follows antirez/qwen-asr.
#pragma once

#include <condition_variable>
#include <cstdint>
#include <functional>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

#include "ggml-backend.h"

struct llama_batch_ext;
struct llama_context;
struct llama_model;
struct llama_vocab;
struct mtmd_context;

namespace qasr {

constexpr int kSampleRate = 16000;

struct Options {
    std::string model;   // decoder GGUF
    std::string mmproj;  // audio encoder GGUF
    ggml_backend_dev_t device = nullptr;  // runs decoder and encoder: a GPU, the CPU, or null for llama.cpp's choice
    float chunk_sec = 1.0f;  // shortest step; longer ones follow from the GPU's speed
    int rollback = 5;        // text tokens left open after each chunk
    int unfixed_chunks = 2;  // cold-start chunks decoded without a text prefix
    int max_new_tokens = 32;
    // Chunks between periodic re-anchors, qwen-asr uses 45; 0 never. Re-anchoring
    // drops the cached audio, and the model then repeats or loses text.
    int reset_interval = 0;
    int threads = 0;  // CPU threads; 0 is half the hardware threads
    int n_ctx = 0;     // KV cache positions; 0 sizes it from the streaming limits and prompt
    int n_ubatch = 256;  // physical batch: smaller compute buffers, prefill is no slower
    bool flash_attn = true;  // off for runtimes whose attention kernels fail, such as ZLUDA
    bool trace = false;  // one JSON line per chunk on stderr
};

// Audio handed over by the protocol thread; the stream thread waits on it.
class LiveAudio {
public:
    void append(const float *samples, size_t count);
    void finish();
    // Waits until `want` samples arrived in total or the input ended, then appends
    // the samples not handed out yet to `out`. Returns whether the input has ended.
    bool wait(int64_t want, std::vector<float> &out);

private:
    std::mutex mutex_;
    std::condition_variable cond_;
    std::vector<float> pending_;
    int64_t taken_ = 0;  // samples already handed out
    bool eof_ = false;
};

class Engine {
public:
    explicit Engine(const Options &options);
    ~Engine();
    Engine(const Engine &) = delete;
    Engine &operator=(const Engine &) = delete;

    // System prompt text for the following recordings, such as spelling hints.
    void set_prompt(const std::string &prompt);
    // Transcribes live audio until it ends. After each chunk `on_partial` gets the
    // committed text plus the unfixed tail; the return value is the final text.
    std::string stream(LiveAudio &audio, const std::function<void(const std::string &)> &on_partial);
    // Seconds spent computing during the last stream, without waiting for audio.
    double compute_seconds() const { return compute_seconds_; }

private:
    struct Window {
        std::vector<float> embd;
        int n_tokens = 0;
        int64_t uid = 0;
    };
    // A decoder input: a text token (first < 0) or audio row `second` of encoder output `first`.
    using Item = std::pair<int64_t, int64_t>;

    int context_bound() const;
    void create_context(size_t prompt_tokens);
    Window encode(const float *samples, size_t count);
    int decode(const std::vector<Item> &items, const std::vector<const Window *> &audio);
    void process(const std::vector<Item> &items, size_t begin, size_t end, bool logits,
                 const std::vector<const Window *> &audio);
    int feed_token(int token);
    int argmax() const;
    std::vector<int> tokenize(const std::string &text) const;
    std::string piece(int token) const;

    Options options_;
    llama_model *model_ = nullptr;
    llama_context *ctx_ = nullptr;
    llama_batch_ext *batch_ = nullptr;
    mtmd_context *mtmd_ = nullptr;
    const llama_vocab *vocab_ = nullptr;
    int n_embd_ = 0;
    int n_vocab_ = 0;
    bool mrope_ = false;
    int64_t next_uid_ = 1;
    std::vector<int> prompt_tokens_;
    std::vector<Item> fed_;  // what the KV cache holds, by position
    size_t reused_ = 0;      // cached positions the last decode kept
    double compute_seconds_ = 0;
};

}  // namespace qasr
