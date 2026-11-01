cmake_minimum_required(VERSION 3.21)
project(qwen-live-worker CXX C)

set(LLAMA_CPP_SOURCE_DIR "" CACHE PATH "llama.cpp source tree")
if (NOT EXISTS "${LLAMA_CPP_SOURCE_DIR}/CMakeLists.txt")
    message(FATAL_ERROR "Set LLAMA_CPP_SOURCE_DIR to a llama.cpp checkout")
endif()

# libllama, libmtmd, and ggml as shared libraries, with the selected GPU backend
# and one CPU backend per x86 instruction set level as modules that ggml loads at
# runtime. The CPU path then uses AVX2 where the processor has it, and the binary
# still runs on processors without; nix/qwen.nix trims the levels to the
# baseline and AVX2. Building ggml builds every
# backend module; GGML_BACKEND_DIR sets where they are installed and looked up.
set(BUILD_SHARED_LIBS ON CACHE BOOL "" FORCE)
set(GGML_BACKEND_DL ON CACHE BOOL "" FORCE)
set(GGML_CPU_ALL_VARIANTS ON CACHE BOOL "" FORCE)
set(LLAMA_BUILD_MTMD ON CACHE BOOL "" FORCE)
set(LLAMA_BUILD_COMMON OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_TOOLS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_SERVER OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_APP OFF CACHE BOOL "" FORCE)
set(LLAMA_OPENSSL OFF CACHE BOOL "" FORCE)
# The worker and the backend modules, which ggml writes to the runtime directory.
# The modules are installed as files, so everything is built with the install
# RPATH: the libraries beside each file, or in the installed library directory.
include(GNUInstallDirs)
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/bin)
set(CMAKE_BUILD_WITH_INSTALL_RPATH ON)
set(CMAKE_INSTALL_RPATH "$ORIGIN;${CMAKE_INSTALL_FULL_LIBDIR}")
add_subdirectory(${LLAMA_CPP_SOURCE_DIR} llama.cpp EXCLUDE_FROM_ALL)

add_executable(qwen-live-worker worker.cpp engine.cpp)
target_compile_features(qwen-live-worker PRIVATE cxx_std_17)
target_link_libraries(qwen-live-worker PRIVATE llama mtmd ggml)

# llama.cpp's own install rules also install its headers and fail outside its
# tree, so the worker installs as its own component: `cmake --install . --component worker`.
# Without GGML_BACKEND_DIR, ggml finds the modules beside the executable.
if (GGML_BACKEND_DIR)
    set(QWEN_BACKEND_DIR ${GGML_BACKEND_DIR})
else()
    set(QWEN_BACKEND_DIR ${CMAKE_INSTALL_BINDIR})
endif()
install(TARGETS qwen-live-worker COMPONENT worker)
install(TARGETS llama mtmd ggml ggml-base LIBRARY COMPONENT worker)
install(DIRECTORY ${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/ DESTINATION ${QWEN_BACKEND_DIR} COMPONENT worker
        FILES_MATCHING PATTERN "${CMAKE_SHARED_MODULE_PREFIX}ggml-*${CMAKE_SHARED_MODULE_SUFFIX}")
