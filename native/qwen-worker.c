#define _GNU_SOURCE
#include "qwen_asr.h"
#ifdef USE_CUDA
#include <cuda_runtime_api.h>
#else
#include <hip/hip_runtime_api.h>
#endif
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* Private local pipe protocol shared with voxtral-live-worker: uint32 byte count
 * followed by event tag, uint32 recording ID and payload. Commands are a uint32
 * float count + PCM; 0 resets and is followed by a uint32 prompt length + UTF-8
 * prompt, UINT32_MAX flushes. After each streaming chunk the whole current
 * hypothesis, which later chunks may revise, is sent as P; at flush the
 * authoritative final transcript as F, then D. */

static uint32_t recording_id = 0;
static pthread_mutex_t output_lock = PTHREAD_MUTEX_INITIALIZER;

static void event(char tag, const char *data, size_t length) {
    uint32_t size = 5 + (uint32_t)length;
    pthread_mutex_lock(&output_lock);
    fwrite(&size, sizeof(size), 1, stdout);
    fputc(tag, stdout);
    fwrite(&recording_id, sizeof(recording_id), 1, stdout);
    if (length) fwrite(data, 1, length, stdout);
    fflush(stdout);
    pthread_mutex_unlock(&output_lock);
}

static void event_text(char tag, const char *text) { event(tag, text, strlen(text)); }

static void event_number(char tag, double value, int integer) {
    char buffer[64];
    if (integer) snprintf(buffer, sizeof(buffer), "%.0f", value);
    else snprintf(buffer, sizeof(buffer), "%.6f", value);
    event_text(tag, buffer);
}

static void fail(const char *message) {
    event_text('E', message);
    exit(1);
}

static double now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static int read_exact(void *buffer, size_t size) {
    return size == 0 || fread(buffer, 1, size, stdin) == size;
}

static void on_partial(const char *text, void *userdata) {
    (void)userdata;
    size_t length = strlen(text), i = length;
    int continuation = 0;
    while (i > 0 && continuation < 3 && ((unsigned char)text[i - 1] & 0xC0) == 0x80) {
        i--;
        continuation++;
    }
    if (i > 0) {
        /* Hold back a trailing UTF-8 sequence that a later chunk completes. */
        unsigned char lead = (unsigned char)text[i - 1];
        int needed = lead >= 0xF0 ? 3 : lead >= 0xE0 ? 2 : lead >= 0xC0 ? 1 : 0;
        if (needed > continuation) length = i - 1;
    }
    event('P', text, length);
}

typedef struct {
    qwen_ctx_t *ctx;
    qwen_live_audio_t live;
    char *text;
} stream_t;

static void *stream_main(void *arg) {
    stream_t *stream = arg;
    stream->text = qwen_transcribe_stream_live(stream->ctx, &stream->live);
    return NULL;
}

static void live_append(qwen_live_audio_t *live, const float *samples, uint32_t count) {
    pthread_mutex_lock(&live->mutex);
    if (live->n_samples + count > live->capacity) {
        int64_t capacity = live->capacity ? live->capacity : 32000;
        while (capacity < live->n_samples + count) capacity *= 2;
        float *grown = realloc(live->samples, (size_t)capacity * sizeof(float));
        if (!grown) fail("Out of memory for audio");
        live->samples = grown;
        live->capacity = capacity;
    }
    memcpy(live->samples + live->n_samples, samples, (size_t)count * sizeof(float));
    live->n_samples += count;
    pthread_cond_signal(&live->cond);
    pthread_mutex_unlock(&live->mutex);
}

static void live_finish(qwen_live_audio_t *live) {
    pthread_mutex_lock(&live->mutex);
    live->eof = 1;
    pthread_cond_signal(&live->cond);
    pthread_mutex_unlock(&live->mutex);
}

#ifdef USE_CUDA
static int check_gpu(void) {
    int devices = 0;
    if (cudaGetDeviceCount(&devices) != cudaSuccess || devices < 1) {
        fprintf(stderr, "No CUDA GPU available\n");
        return 1;
    }
    struct cudaDeviceProp properties;
    if (cudaGetDeviceProperties(&properties, 0) != cudaSuccess) {
        fprintf(stderr, "Cannot query the CUDA GPU\n");
        return 1;
    }
    /* The build targets compute capability 7.5 and newer. */
    if (properties.major * 10 + properties.minor < 75) {
        fprintf(stderr, "%s (compute capability %d.%d) is older than 7.5\n", properties.name,
                properties.major, properties.minor);
        return 1;
    }
    return 0;
}
#else
static int check_gpu(void) {
    int devices = 0;
    if (hipGetDeviceCount(&devices) != hipSuccess || devices < 1) {
        fprintf(stderr, "No ROCm GPU available\n");
        return 1;
    }
    hipDeviceProp_t properties;
    if (hipGetDeviceProperties(&properties, 0) != hipSuccess) {
        fprintf(stderr, "Cannot query the ROCm GPU\n");
        return 1;
    }
    if (properties.warpSize != 32) {
        fprintf(stderr, "%s (%s) is not a wave32 GPU\n", properties.name, properties.gcnArchName);
        return 1;
    }
    return 0;
}
#endif

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--check-gpu")) return check_gpu();
    if (argc != 2) {
        fprintf(stderr, "Usage: qwen-live-worker MODEL_DIR\n");
        return 2;
    }
    event_text('H', "qwen-1");
    double started = now();
    if (check_gpu()) fail("No supported GPU available");
    qwen_verbose = 0;
    qwen_ctx_t *ctx = qwen_load(argv[1]);
    if (!ctx) fail("Cannot load model");
    event_number('L', now() - started, 0);
    /* Warm up kernels and graphs on a second of silence before the first recording. */
    float *silence = calloc(16000, sizeof(float));
    if (!silence) fail("Out of memory for warmup");
    char *warm = qwen_transcribe_audio(ctx, silence, 16000);
    if (!warm) fail("Warmup failed");
    free(warm);
    free(silence);
    /* The official streaming path conditions each chunk on the previous text. */
    ctx->past_text_conditioning = 1;
    /* One-second chunks update the draft about once a second for about a quarter
     * of real time on an RX 7900 XT; the two cold-start chunks stay, since one
     * commits duplicated opening words. */
    ctx->stream_chunk_sec = 1.0f;
    qwen_set_partial_callback(ctx, on_partial, NULL);
    event_number('R', now() - started, 0);

    stream_t stream;
    pthread_t thread;
    int recording = 0;
    uint32_t samples = 0;
    float *buffer = malloc(16000 * sizeof(float));
    if (!buffer) fail("Out of memory for audio");
    for (;;) {
        uint32_t count;
        if (!read_exact(&count, sizeof(count))) {
            if (feof(stdin) && !recording) return 0;
            fail("Truncated command");
        }
        if (count == 0) {
            uint32_t length;
            if (recording || !read_exact(&length, sizeof(length)) || length > (1u << 20))
                fail("Invalid recording reset");
            char *prompt = calloc(length + 1, 1);
            if (!prompt || !read_exact(prompt, length)) fail("Truncated prompt");
            if (qwen_set_prompt(ctx, prompt) != 0) fail("Cannot set prompt");
            free(prompt);
            memset(&stream, 0, sizeof(stream));
            stream.ctx = ctx;
            pthread_mutex_init(&stream.live.mutex, NULL);
            pthread_cond_init(&stream.live.cond, NULL);
            ++recording_id;
            samples = 0;
            recording = 1;
            event('S', NULL, 0);
            if (pthread_create(&thread, NULL, stream_main, &stream) != 0) fail("Cannot start stream");
            continue;
        }
        if (!recording) fail("Invalid PCM packet");
        if (count == UINT32_MAX) {
            live_finish(&stream.live);
            pthread_join(thread, NULL);
            if (!stream.text) fail("Streaming inference failed");
            event_text('F', stream.text);
            /* Compute time only; the stream thread otherwise waits for audio. */
            event_number('D', ctx->perf_total_ms / 1000.0, 0);
            free(stream.text);
            free(stream.live.samples);
            pthread_mutex_destroy(&stream.live.mutex);
            pthread_cond_destroy(&stream.live.cond);
            recording = 0;
            continue;
        }
        if (count > 16000) fail("Invalid PCM packet");
        if (!read_exact(buffer, (size_t)count * sizeof(float))) fail("Truncated PCM packet");
        live_append(&stream.live, buffer, count);
        samples += count;
        event_number('A', samples, 1);
    }
}
