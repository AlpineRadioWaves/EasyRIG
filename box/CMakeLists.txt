# PICO_SDK_PATH has to point to the Pico SDK 2.x.   cmake -S . -B build && cmake --build build
cmake_minimum_required(VERSION 3.13)
include($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)
set(PICO_BOARD pico)  # also right for the Pico W: its radio is not used
project(EasyRIG-Key C CXX ASM)
set(CMAKE_C_STANDARD 11)
pico_sdk_init()

add_executable(EasyRIG-Key main.c usb_descriptors.c)
target_include_directories(EasyRIG-Key PRIVATE ${CMAKE_CURRENT_LIST_DIR})
target_compile_options(EasyRIG-Key PRIVATE -Wall -Wextra)
target_link_libraries(EasyRIG-Key pico_stdlib pico_bootrom pico_unique_id hardware_pwm hardware_sync tinyusb_device tinyusb_board)
pico_add_extra_outputs(EasyRIG-Key)
