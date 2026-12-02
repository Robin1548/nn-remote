include(FetchContent)
if(POLICY CMP0135)
    cmake_policy(SET CMP0135 NEW)
endif()

# Pin the HTTP/WebSocket and JSON parsers instead of implementing wire parsing in the app.
FetchContent_Declare(httplib_headers
    URL https://codeload.github.com/yhirose/cpp-httplib/tar.gz/refs/tags/v0.69.0
    URL_HASH SHA256=b3c60c5bc4c86dfa5b84281229d31c5ac975bc1b99707104fa912f9982e342f1
    SOURCE_SUBDIR nn_headers_only)
FetchContent_Declare(json_headers
    URL https://codeload.github.com/nlohmann/json/tar.gz/refs/tags/v3.12.0
    URL_HASH SHA256=4b92eb0c06d10683f7447ce9406cb97cd4b453be18d7279320f7b2f025c10187
    SOURCE_SUBDIR nn_headers_only)
# Build only the VNC client used to reach the device's loopback service.
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
set(WITH_LIBVNCCLIENT ON CACHE BOOL "" FORCE)
set(WITH_ZLIB ON CACHE BOOL "" FORCE)
foreach(option WITH_LIBVNCSERVER WITH_LZO WITH_JPEG WITH_PNG WITH_SDL WITH_GTK WITH_LIBSSHTUNNEL
    WITH_GNUTLS WITH_OPENSSL WITH_SYSTEMD WITH_GCRYPT WITH_FFMPEG WITH_TIGHTVNC_FILETRANSFER
    WITH_WEBSOCKETS WITH_SASL WITH_XCB WITH_EXAMPLES WITH_TESTS WITH_QT LIBVNCSERVER_INSTALL)
    set(${option} OFF CACHE BOOL "" FORCE)
endforeach()
FetchContent_Declare(libvnc
    URL https://codeload.github.com/LibVNC/libvncserver/zip/8c71f093189b3eba77529240140bcb72eb1481ed
    URL_HASH SHA256=a0aacd819feff885fac1001e56f4b2075ccae1add5aacceb4c412af36a6c5f21)
FetchContent_MakeAvailable(httplib_headers json_headers libvnc)

set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/kaihong-viewer.html" "${CMAKE_CURRENT_SOURCE_DIR}/kaihong-viewer.js")
file(READ "${CMAKE_CURRENT_SOURCE_DIR}/kaihong-viewer.html" nn_html)
file(READ "${CMAKE_CURRENT_SOURCE_DIR}/kaihong-viewer.js" nn_js)
configure_file(web_assets.h.in "${CMAKE_CURRENT_BINARY_DIR}/web_assets.h" @ONLY)

target_sources(nn_decoder PRIVATE share.cpp share_input.cpp share_vnc.cpp)
target_include_directories(nn_decoder PRIVATE "${httplib_headers_SOURCE_DIR}"
    "${json_headers_SOURCE_DIR}/single_include" "${CMAKE_CURRENT_BINARY_DIR}"
    "${libvnc_SOURCE_DIR}/include" "${libvnc_BINARY_DIR}/include")
target_link_options(nn_decoder PRIVATE -Wl,--exclude-libs,ALL)
target_link_libraries(nn_decoder PRIVATE vncclient libpixelmap.so libimage_packer.so)
