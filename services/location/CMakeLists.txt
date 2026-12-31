cmake_minimum_required(VERSION 3.20)
project(location LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Prefer gRPC's CMake config; fall back to pkg-config (Debian/Ubuntu packages).
find_package(gRPC CONFIG QUIET)
if(gRPC_FOUND)
  set(GRPCPP gRPC::grpc++)
else()
  find_package(PkgConfig REQUIRED)
  pkg_check_modules(GRPCPP_PC REQUIRED IMPORTED_TARGET grpc++)
  set(GRPCPP PkgConfig::GRPCPP_PC)
endif()

add_executable(location src/main.cpp)
target_link_libraries(location PRIVATE ${GRPCPP})
