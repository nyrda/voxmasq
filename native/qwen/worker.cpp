// Streaming worker on Voxmasq's private local pipe protocol, "qwen-1".
//
// Events are a uint32 byte count, then the tag, a uint32 recording ID and the
// payload. Commands are a uint32 float count and PCM; 0 resets and is followed
// by a uint32 prompt length and the UTF-8 prompt, UINT32_MAX flushes. After each
// streaming chunk the whole current hypothesis, which later chunks may revise,
// is sent as P; at flush the final transcript as F, then D with compute seconds.

#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

#include "engine.h"
#include "ggml-backend.h"

namespace {

uint32_t recording_id = 0;
std::mutex output_lock;

void event(char tag, const char *data, size_t length) {
    std::lock_guard<std::mutex> lock(output_lock);
    uint32_t size = 5 + (uint32_t)length;
    fwrite(&size, sizeof(size), 1, stdout);
    fputc(tag, stdout);
    fwrite(&recording_id, sizeof(recording_id), 1, stdout);
    if (length) fwrite(data, 1, length, stdout);
    fflush(stdout);
}

void event(char tag, const std::string &text) { event(tag, text.data(), text.size()); }

[[noreturn]] void fail(const std::string &message) {
    event('E', message);
    exit(1);
}

bool read_exact(void *buffer, size_t size) { return size == 0 || fread(buffer, 1, size, stdin) == size; }

// Bytes before a trailing incomplete UTF-8 sequence: a token can end inside a
// character, which a later chunk completes or, at the end, never does.
size_t complete_utf8(const std::string &text) {
    size_t length = text.size(), i = length;
    int continuation = 0;
    while (i > 0 && continuation < 3 && ((unsigned char)text[i - 1] & 0xC0) == 0x80) {
        i--;
        continuation++;
    }
    if (i > 0) {
        unsigned char lead = (unsigned char)text[i - 1];
        int needed = lead >= 0xF0 ? 3 : lead >= 0xE0 ? 2 : lead >= 0xC0 ? 1 : 0;
        if (needed > continuation) length = i - 1;
    }
    return length;
}

void partial(const std::string &text) { event('P', text.data(), complete_utf8(text)); }

ggml_backend_dev_t gpu() {
    for (size_t i = 0; i < ggml_backend_dev_count(); i++) {
        ggml_backend_dev_t device = ggml_backend_dev_get(i);
        if (ggml_backend_dev_type(device) == GGML_BACKEND_DEVICE_TYPE_GPU) return device;
    }
    // Otherwise an integrated GPU, such as the Steam Deck's APU.
    for (size_t i = 0; i < ggml_backend_dev_count(); i++) {
        ggml_backend_dev_t device = ggml_backend_dev_get(i);
        if (ggml_backend_dev_type(device) == GGML_BACKEND_DEVICE_TYPE_IGPU) return device;
    }
    return nullptr;
}

// llama.cpp's Vulkan backend puts device buffers in host-visible VRAM when the
// GPU exposes it. On an Arc A770 under Windows that makes the encoder and prefill
// more than twice as slow, and Windows counts the mapped VRAM as process memory,
// so Intel GPUs get device-only memory. llama.cpp reads the setting when it
// first opens the device.
void prefer_device_memory() {
    ggml_backend_dev_t device = gpu();
    if (!device || getenv("GGML_VK_DISABLE_HOST_VISIBLE_VIDMEM")) return;
    if (!strstr(ggml_backend_dev_description(device), "Intel")) return;
#ifdef _WIN32
    _putenv_s("GGML_VK_DISABLE_HOST_VISIBLE_VIDMEM", "1");
#else
    setenv("GGML_VK_DISABLE_HOST_VISIBLE_VIDMEM", "1", 0);
#endif
}

// A directory holds the decoder GGUF and the encoder GGUF named mmproj-*.
bool find_models(const std::filesystem::path &dir, qasr::Options &options) {
    std::error_code error;
    for (const auto &entry : std::filesystem::directory_iterator(dir, error)) {
        std::string name = entry.path().filename().string();
        if (entry.path().extension() != ".gguf") continue;
        (name.rfind("mmproj", 0) == 0 ? options.mmproj : options.model) = entry.path().string();
    }
    return !options.model.empty() && !options.mmproj.empty();
}

double seconds_since(std::chrono::steady_clock::time_point start) {
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

}  // namespace

int main(int argc, char **argv) {
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#endif
    // The GPU and CPU backends are shared libraries that ggml loads at runtime,
    // with the best of the built CPU backends that this processor supports.
    // They are installed beside the worker. Loading only from its directory
    // keeps ggml from also taking modules from the working directory, or from
    // another llama.cpp through GGML_BACKEND_PATH.
    std::error_code self_error;
    std::filesystem::path self = std::filesystem::read_symlink("/proc/self/exe", self_error);
    if (self_error) {
        fprintf(stderr, "Cannot find the worker's directory: %s\n", self_error.message().c_str());
        return 2;
    }
    unsetenv("GGML_BACKEND_PATH");
    ggml_backend_load_all_from_path(self.parent_path().string().c_str());
    if (argc == 2 && !strcmp(argv[1], "--check-gpu")) {
        for (size_t i = 0; i < ggml_backend_dev_count(); i++) {
            ggml_backend_dev_t device = ggml_backend_dev_get(i);
            fprintf(stderr, "device %zu: %s (%s), type %d\n", i, ggml_backend_dev_name(device),
                    ggml_backend_dev_description(device), (int)ggml_backend_dev_type(device));
        }
        ggml_backend_dev_t device = gpu();
        if (!device) {
            fprintf(stderr, "No supported GPU available\n");
            return 1;
        }
        printf("%s (%s)\n", ggml_backend_dev_name(device), ggml_backend_dev_description(device));
        return 0;
    }
    qasr::Options options;
    bool cpu = false;
    int arg = 1;
    for (; arg + 1 < argc && !strncmp(argv[arg], "--", 2); arg += 2) {
        std::string flag = argv[arg], value = argv[arg + 1];
        if (flag == "--device" && (value == "gpu" || value == "cpu")) {
            cpu = value == "cpu";
        } else if (flag == "--threads" && atoi(value.c_str()) > 0) {
            options.threads = atoi(value.c_str());
        } else {
            arg = argc;  // an unknown option prints the usage
        }
    }
    if (argc - arg == 1 && std::filesystem::is_directory(argv[arg])) {
        if (!find_models(argv[arg], options)) {
            fprintf(stderr, "%s holds no decoder and mmproj GGUF\n", argv[arg]);
            return 2;
        }
    } else if (argc - arg == 2) {
        options.model = argv[arg];
        options.mmproj = argv[arg + 1];
    } else {
        fprintf(stderr,
                "Usage: qwen-live-worker [--device gpu|cpu] [--threads N] MODEL_DIR | MODEL.gguf MMPROJ.gguf\n"
                "       qwen-live-worker --check-gpu\n");
        return 2;
    }
    if (const char *trace = getenv("QWEN_LLAMA_TRACE")) options.trace = *trace && strcmp(trace, "0");
    if (const char *chunk = getenv("QWEN_LLAMA_CHUNK_SEC")) options.chunk_sec = (float)atof(chunk);
    if (const char *flash = getenv("QWEN_LLAMA_FLASH_ATTN")) options.flash_attn = strcmp(flash, "0") != 0;
    if (const char *n_ctx = getenv("QWEN_LLAMA_CTX")) options.n_ctx = atoi(n_ctx);
    if (const char *threads = getenv("QWEN_LLAMA_THREADS")) options.threads = atoi(threads);
    if (const char *reset = getenv("QWEN_LLAMA_RESET_CHUNKS")) options.reset_interval = atoi(reset);
    if (const char *n_ubatch = getenv("QWEN_LLAMA_UBATCH")) options.n_ubatch = atoi(n_ubatch);

    event('H', "qwen-1");
    auto started = std::chrono::steady_clock::now();
    std::unique_ptr<qasr::Engine> engine;
    // Without --device cpu, no GPU is an error rather than a silent CPU fallback:
    // the CPU suits the 0.6B model, and Voxmasq chooses it explicitly.
    if (cpu) {
        options.device = ggml_backend_dev_by_type(GGML_BACKEND_DEVICE_TYPE_CPU);
    } else {
        prefer_device_memory();
        options.device = gpu();
    }
    if (!options.device) fail(cpu ? "No CPU backend available" : "No supported GPU available");
    try {
        engine = std::make_unique<qasr::Engine>(options);
    } catch (const std::exception &error) {
        fail(std::string("Cannot load model: ") + error.what());
    }
    fprintf(stderr, "qwen-live-worker: %s (%s)\n", ggml_backend_dev_name(options.device),
            ggml_backend_dev_description(options.device));
    event('L', std::to_string(seconds_since(started)));
    // Warm up from the largest window down to one second so clip allocates its
    // compute buffer once at peak size and compiles every shape. The CPU
    // compiles no shaders: one second checks the pipeline, and all eight took seconds.
    try {
        for (int seconds = cpu ? 1 : 8; seconds >= 1; seconds--) {
            qasr::LiveAudio silence;
            std::vector<float> zeros((size_t)seconds * qasr::kSampleRate, 0.0f);
            silence.append(zeros.data(), zeros.size());
            silence.finish();
            engine->stream(silence, [](const std::string &) {});
        }
    } catch (const std::exception &error) {
        fail(std::string("Warmup failed: ") + error.what());
    }
    event('R', std::to_string(seconds_since(started)));

    std::unique_ptr<qasr::LiveAudio> audio;
    std::thread thread;
    std::string text, error;
    std::atomic<bool> failed{false};
    uint32_t samples = 0;
    std::vector<float> buffer(qasr::kSampleRate);
    for (;;) {
        uint32_t count;
        if (!read_exact(&count, sizeof(count))) {
            if (feof(stdin) && !audio) return 0;
            fail("Truncated command");
        }
        if (count == 0) {
            uint32_t length;
            if (audio || !read_exact(&length, sizeof(length)) || length > (1u << 20))
                fail("Invalid recording reset");
            std::string prompt(length, '\0');
            if (!read_exact(prompt.data(), length)) fail("Truncated prompt");
            engine->set_prompt(prompt);
            audio = std::make_unique<qasr::LiveAudio>();
            ++recording_id;
            samples = 0;
            text.clear();
            error.clear();
            failed = false;
            event('S', nullptr, 0);
            if (options.trace) fprintf(stderr, "{\"recording\":%u}\n", recording_id);
            thread = std::thread([&, live = audio.get()] {
                try {
                    text = engine->stream(*live, partial);
                } catch (const std::exception &e) {
                    error = e.what();
                    failed = true;
                }
            });
            continue;
        }
        if (!audio) fail("Invalid PCM packet");
        // Report a failed stream now rather than when the recording stops.
        if (failed) {
            thread.join();
            fail("Streaming inference failed: " + error);
        }
        if (count == UINT32_MAX) {
            audio->finish();
            thread.join();
            audio.reset();
            if (!error.empty()) fail("Streaming inference failed: " + error);
            event('F', text.data(), complete_utf8(text));
            event('D', std::to_string(engine->compute_seconds()));
            continue;
        }
        if (count > (uint32_t)qasr::kSampleRate) fail("Invalid PCM packet");
        if (!read_exact(buffer.data(), (size_t)count * sizeof(float))) fail("Truncated PCM packet");
        audio->append(buffer.data(), count);
        samples += count;
        event('A', std::to_string(samples));
    }
}
