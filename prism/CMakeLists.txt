cmake_minimum_required(VERSION 3.16)
project(prism VERSION 1.0.0 LANGUAGES C)

option(PRISM_BUILD_EXAMPLES "Build the examples" ON)
option(PRISM_BUILD_TESTS "Build the tests" ON)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_VISIBILITY_PRESET hidden)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
find_package(Threads REQUIRED)

add_library(prism src/prism_engine.c src/prism.c)
target_include_directories(prism
  PUBLIC $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include> $<INSTALL_INTERFACE:include>
  PRIVATE src src/pocketry)
target_compile_definitions(prism PRIVATE pk_module_entry=prism__module_entry PK_EXPORT=)
if(BUILD_SHARED_LIBS)
  target_compile_definitions(prism PRIVATE PRISM_SHARED)
endif()
if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(prism PRIVATE -fno-math-errno -fno-trapping-math -Wall -Wextra -Wno-unused-parameter)
endif()
if(NOT WIN32)
  target_link_libraries(prism PRIVATE m)
endif()
target_link_libraries(prism PRIVATE Threads::Threads)

if(PRISM_BUILD_EXAMPLES)
  add_executable(render_chord examples/render_chord.c)
  target_link_libraries(render_chord PRIVATE prism)
endif()

if(PRISM_BUILD_TESTS)
  enable_testing()
  add_executable(test_prism tests/test_prism.c)
  target_link_libraries(test_prism PRIVATE prism)
  if(NOT WIN32)
    target_link_libraries(test_prism PRIVATE m)
  endif()
  add_test(NAME prism COMMAND test_prism)
endif()

include(GNUInstallDirs)
install(TARGETS prism EXPORT prism-targets
  ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR} LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
  RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
install(FILES include/prism.h DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})
install(EXPORT prism-targets NAMESPACE prism:: DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/prism)
