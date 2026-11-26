cmake_minimum_required(VERSION 3.28)
project(qwen-live-worker CXX C)

if (NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

# The worker, its libraries, and the ggml backend modules all install into one
# private directory, relative to the install prefix, so they never meet a
# distribution's own llama.cpp in the shared library directory. Voxmasq looks
# for the worker in <prefix>/lib/voxmasq.
set(VOXMASQ_PRIVATE_DIR "lib/voxmasq" CACHE STRING "Private directory for the worker, relative to the prefix")

# llama.cpp comes from the archive pinned in ../llama.cpp/source.json, checked
# against its SHA-256 and patched with the patches listed there. Nix reads the
# same file, downloads the archive, and passes it as LLAMA_CPP_ARCHIVE.
# LLAMA_CPP_SOURCE_DIR builds an existing tree as is, without the patches.
set(LLAMA_CPP_SOURCE_DIR "" CACHE PATH "Build this llama.cpp tree as is instead of the pinned archive")
set(LLAMA_CPP_ARCHIVE "" CACHE FILEPATH "A local copy of the pinned llama.cpp archive")

set(pin_dir ${CMAKE_CURRENT_SOURCE_DIR}/../llama.cpp)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${pin_dir}/source.json)
file(READ ${pin_dir}/source.json pin)
string(JSON pin_url GET "${pin}" url)
string(JSON pin_sha256 GET "${pin}" sha256)
string(JSON pin_patches LENGTH "${pin}" patches)

# libllama, libmtmd, and ggml as shared libraries, with the selected GPU backend
# and one CPU backend per x86 instruction set level as modules that ggml loads at
# runtime. The CPU path then uses AVX2 where the processor has it, and the binary
# still runs on processors without. patches/cpu-variants.patch trims the levels
# to the baseline and AVX2. Building ggml builds every backend module.
set(BUILD_SHARED_LIBS ON CACHE BOOL "" FORCE)
set(GGML_BACKEND_DL ON CACHE BOOL "" FORCE)
set(GGML_CPU_ALL_VARIANTS ON CACHE BOOL "" FORCE)
# The worker loads the modules from its own directory, so no build path is baked in.
set(GGML_BACKEND_DIR "" CACHE PATH "" FORCE)
set(LLAMA_BUILD_MTMD ON CACHE BOOL "" FORCE)
set(LLAMA_BUILD_COMMON OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_TOOLS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_SERVER OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_APP OFF CACHE BOOL "" FORCE)
set(LLAMA_OPENSSL OFF CACHE BOOL "" FORCE)
# llama.cpp writes its libraries and ggml its backend modules to the runtime
# directory. The modules are installed as files, so everything is built with
# the install RPATH: the libraries beside each file, and nothing else.
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/bin)
set(CMAKE_BUILD_WITH_INSTALL_RPATH ON)
set(CMAKE_INSTALL_RPATH "$ORIGIN")

if (LLAMA_CPP_SOURCE_DIR)
    if (NOT EXISTS "${LLAMA_CPP_SOURCE_DIR}/CMakeLists.txt")
        message(FATAL_ERROR "LLAMA_CPP_SOURCE_DIR is not a llama.cpp tree: ${LLAMA_CPP_SOURCE_DIR}")
    endif()
    add_subdirectory(${LLAMA_CPP_SOURCE_DIR} llama.cpp EXCLUDE_FROM_ALL)
else()
    if (LLAMA_CPP_ARCHIVE)
        set(llama_url ${LLAMA_CPP_ARCHIVE})
    else()
        set(llama_url ${pin_url})
    endif()
    set(patch_command)
    if (pin_patches GREATER 0)
        find_program(PATCH_EXECUTABLE patch REQUIRED)
        math(EXPR last "${pin_patches} - 1")
        foreach (index RANGE ${last})
            string(JSON patch GET "${pin}" patches ${index})
            list(APPEND patch_command COMMAND ${PATCH_EXECUTABLE} -p1 --forward --input ${pin_dir}/${patch})
        endforeach()
        list(POP_FRONT patch_command)
    endif()
    include(FetchContent)
    FetchContent_Declare(llama_cpp
        URL ${llama_url}
        URL_HASH SHA256=${pin_sha256}
        DOWNLOAD_EXTRACT_TIMESTAMP ON
        PATCH_COMMAND ${patch_command}
        EXCLUDE_FROM_ALL)
    FetchContent_MakeAvailable(llama_cpp)
endif()

add_executable(qwen-live-worker worker.cpp engine.cpp)
target_compile_features(qwen-live-worker PRIVATE cxx_std_17)
target_link_libraries(qwen-live-worker PRIVATE llama mtmd ggml)

# llama.cpp's own install rules also install its headers and tools, so the
# worker installs as its own component: `cmake --install BUILD --component worker`.
install(TARGETS qwen-live-worker RUNTIME DESTINATION ${VOXMASQ_PRIVATE_DIR} COMPONENT worker)
install(TARGETS llama mtmd ggml ggml-base
        LIBRARY DESTINATION ${VOXMASQ_PRIVATE_DIR} COMPONENT worker NAMELINK_SKIP)
# The worker's directory is the runtime directory, with the configuration's
# subdirectory under a multi-config generator.
install(DIRECTORY $<TARGET_FILE_DIR:qwen-live-worker>/ DESTINATION ${VOXMASQ_PRIVATE_DIR} COMPONENT worker
        FILES_MATCHING PATTERN "${CMAKE_SHARED_MODULE_PREFIX}ggml-*${CMAKE_SHARED_MODULE_SUFFIX}"
        PATTERN "${CMAKE_SHARED_LIBRARY_PREFIX}ggml-base${CMAKE_SHARED_LIBRARY_SUFFIX}" EXCLUDE)
