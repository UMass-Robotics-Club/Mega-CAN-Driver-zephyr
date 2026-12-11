# Copyright (c) 2026
# SPDX-License-Identifier: Apache-2.0

cmake_minimum_required(VERSION 3.20.0)

list(APPEND BOARD_ROOT ${CMAKE_CURRENT_SOURCE_DIR}/..)

find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(mega_can_mittest)

# frame code shared with the real firmware in ../app
target_include_directories(app PRIVATE ../app/src)
target_sources(app PRIVATE src/main.c ../app/src/robstride.c ../app/src/mit.c)

# Fallback if the board's UART RX does not work: keys to run at boot, e.g.
#   west build ... -- -DMITTEST_AUTO=p
if(DEFINED MITTEST_AUTO)
  target_compile_definitions(app PRIVATE MITTEST_AUTO="${MITTEST_AUTO}")
endif()
