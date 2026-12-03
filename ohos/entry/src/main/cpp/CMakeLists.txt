cmake_minimum_required(VERSION 3.16)
project(nn_decoder LANGUAGES C CXX)

add_library(nn_decoder SHARED decoder.cpp)
target_compile_features(nn_decoder PRIVATE cxx_std_17)
target_compile_options(nn_decoder PRIVATE -Wall -Wextra)
target_link_libraries(nn_decoder PRIVATE libace_napi.z.so libnative_window.so
    libnative_media_codecbase.so libnative_media_core.so libnative_media_vdec.so)

include(share.cmake)
