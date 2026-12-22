// A stand-in for Arduino.h, for tests/test_systems_drive.py: it lets the program FORGE writes be compiled and run on a
// computer. Time is simulated, and every change of a pin is printed ("w time pin level"), as is every delay ("d time").
#pragma once
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#define HIGH 1
#define LOW 0
#define OUTPUT 1
#define PI 3.1415926535897932
#define min(a, b) ((a) < (b) ? (a) : (b))
#define max(a, b) ((a) > (b) ? (a) : (b))

static unsigned long long sim_us = 0;
static int sim_level[100];
static int sim_output[100];

inline void pinMode(int pin, int mode) { sim_output[pin] = mode == OUTPUT; printf("m %d\n", pin); }
inline void digitalWrite(int pin, int level) {
  if (sim_level[pin] != level) { sim_level[pin] = level; printf("w %llu %d %d\n", sim_us, pin, level); }
}
inline unsigned long micros() { return (unsigned long)(++sim_us); }
inline void delayMicroseconds(unsigned long us) { sim_us += us; }
inline void delay(unsigned long ms) { sim_us += 1000ULL * ms; printf("d %llu\n", sim_us); }
