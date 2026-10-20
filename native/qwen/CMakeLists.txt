cmake_minimum_required(VERSION 3.21)
project(qwen-live-worker CXX C)

set(LLAMA_CPP_SOURCE_DIR "" CACHE PATH "llama.cpp source tree")
if (NOT EXISTS "${LLAMA_CPP_SOURCE_DIR}/CMakeLists.txt")
    message(FATAL_ERROR "Set LLAMA_CPP_SOURCE_DIR to a llama.cpp checkout")
endif()

# One static binary: libllama, libmtmd and the selected ggml backends linked in.
set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_MTMD ON CACHE BOOL "" FORCE)
set(LLAMA_BUILD_COMMON OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_TOOLS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_SERVER OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_APP OFF CACHE BOOL "" FORCE)
set(LLAMA_OPENSSL OFF CACHE BOOL "" FORCE)
add_subdirectory(${LLAMA_CPP_SOURCE_DIR} llama.cpp EXCLUDE_FROM_ALL)

add_executable(qwen-live-worker worker.cpp engine.cpp)
target_compile_features(qwen-live-worker PRIVATE cxx_std_17)
target_link_libraries(qwen-live-worker PRIVATE llama mtmd ggml)
install(TARGETS qwen-live-worker)
