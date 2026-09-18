#include "voxtral.h"
#include <chrono>
#include <cstring>
#include <iostream>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

// Private local pipe protocol: uint32 byte count followed by event tag + payload.
// Commands are uint32 float count + PCM; 0 resets, UINT32_MAX flushes.
static uint32_t recording_id = 0;
static void event(char tag, const std::string & data = {}) {
    uint32_t size = 5 + data.size();
    std::cout.write(reinterpret_cast<const char *>(&size), sizeof(size));
    std::cout.put(tag);
    std::cout.write(reinterpret_cast<const char *>(&recording_id), sizeof(recording_id));
    std::cout.write(data.data(), data.size());
    std::cout.flush();
}
using Clock = std::chrono::steady_clock;
static double seconds(Clock::time_point start) {
    return std::chrono::duration<double>(Clock::now() - start).count();
}
static bool vulkan_available() {
    for (size_t i = 0; i < ggml_backend_reg_count(); ++i) {
        auto reg = ggml_backend_reg_get(i);
        if (std::strstr(ggml_backend_reg_name(reg), "Vulkan") && ggml_backend_reg_dev_count(reg)) return true;
    }
    return false;
}
int main(int argc, char ** argv) {
    try {
        if (argc == 2 && !std::strcmp(argv[1], "--check-vulkan")) {
            if (!vulkan_available()) {
                std::cerr << "No Vulkan device available\n";
                return 1;
            }
            return 0;
        }
        if (argc != 4) throw std::runtime_error("Usage: voxtral-live-worker MODEL THREADS DELAY_MS");
        event('H', "1");
        auto started = Clock::now();
        if (!vulkan_available()) throw std::runtime_error("No Vulkan device available");
        auto logger = [](voxtral_log_level level, const std::string & text) {
            if (level <= voxtral_log_level::warn) std::cerr << text << '\n';
        };
        std::unique_ptr<voxtral_model, decltype(&voxtral_model_free)> model(
            voxtral_model_load_from_file(argv[1], logger, voxtral_gpu_backend::vulkan), voxtral_model_free);
        if (!model) throw std::runtime_error("Cannot load model");
        voxtral_context_params params;
        params.live = true;
        params.gpu = voxtral_gpu_backend::vulkan;
        params.n_threads = std::stoi(argv[2]);
        params.transcription_delay_ms = std::stoi(argv[3]);
        params.logger = logger;
        params.log_level = voxtral_log_level::warn;
        std::unique_ptr<voxtral_context, decltype(&voxtral_free)> ctx(voxtral_init_from_model(model.get(), params), voxtral_free);
        if (!ctx || !voxtral_live_reset(*ctx)) throw std::runtime_error("Cannot initialize Vulkan streaming context");
        event('L', std::to_string(seconds(started)));
        std::vector<float> warmup(10240, 0.0f);
        if (!voxtral_live_push(*ctx, warmup, false, [](const auto &) {}) ||
            !voxtral_live_push(*ctx, {}, true, [](const auto &) {})) throw std::runtime_error("Warmup failed");
        event('R', std::to_string(seconds(started)));
        bool recording = false;
        double inference = 0;
        uint32_t samples = 0;
        while (true) {
            uint32_t count;
            if (!std::cin.read(reinterpret_cast<char *>(&count), sizeof(count))) {
                if (std::cin.eof() && std::cin.gcount() == 0) return 0;
                throw std::runtime_error("Truncated command");
            }
            if (count == 0) {
                if (recording || !voxtral_live_reset(*ctx)) throw std::runtime_error("Invalid recording reset");
                ++recording_id;
                samples = 0;
                recording = true;
                inference = 0;
                event('S');
                continue;
            }
            bool final = count == std::numeric_limits<uint32_t>::max();
            if (!recording || (!final && count > 16000)) throw std::runtime_error("Invalid PCM packet");
            std::vector<float> audio(final ? 0 : count);
            if (!audio.empty() && !std::cin.read(reinterpret_cast<char *>(audio.data()), audio.size() * sizeof(float)))
                throw std::runtime_error("Truncated PCM packet");
            auto tick = Clock::now();
            if (!voxtral_live_push(*ctx, audio, final, [](const auto & text) { if (!text.empty()) event('T', text); }))
                throw std::runtime_error("Streaming inference failed or recording exceeded 60 seconds");
            inference += seconds(tick);
            if (!final) { samples += count; event('A', std::to_string(samples)); }
            if (final) { recording = false; event('D', std::to_string(inference)); }
        }
    } catch (const std::exception & error) {
        event('E', error.what());
        return 1;
    }
}
