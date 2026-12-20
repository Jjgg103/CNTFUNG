cmake_minimum_required(VERSION 3.20)
project(Engenie VERSION 1.0.0 DESCRIPTION "Motor de identificación de circuitos equivalentes" LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Tipo de compilación" FORCE)
endif()

find_package(Threads REQUIRED)

# --- biblioteca del motor ----------------------------------------------------
add_library(engenie_core STATIC
        src/Json.cpp
        src/LinearAlgebra.cpp
        src/Circuit.cpp
        src/Spectrum.cpp
        src/Optimizer.cpp
        src/Fitter.cpp
        src/KramersKronig.cpp
        src/ModelSearch.cpp
        src/Physics.cpp
        src/Engine.cpp
        include/engenie/Json.hpp
        include/engenie/LinearAlgebra.hpp
        include/engenie/Circuit.hpp
        include/engenie/Spectrum.hpp
        include/engenie/Optimizer.hpp
        include/engenie/Fitter.hpp
        include/engenie/KramersKronig.hpp
        include/engenie/ModelSearch.hpp
        include/engenie/Physics.hpp
        include/engenie/Engine.hpp)
target_include_directories(engenie_core PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)
target_link_libraries(engenie_core PUBLIC Threads::Threads)
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(engenie_core PRIVATE -Wall -Wextra -Wpedantic)
endif()

# --- ejecutable (lo invoca Python) -----------------------------------------------
add_executable(engenie app/main.cpp)
target_link_libraries(engenie PRIVATE engenie_core)

# --- pruebas -----------------------------------------------------------------------
enable_testing()
add_executable(engenie_tests tests/test_main.cpp)
target_link_libraries(engenie_tests PRIVATE engenie_core)
target_compile_definitions(engenie_tests PRIVATE ENGENIE_SOURCE_DIR="${CMAKE_CURRENT_SOURCE_DIR}")
add_test(NAME engenie_tests COMMAND engenie_tests)
add_test(NAME engenie_demo COMMAND engenie --demo --quiet)
