/* pk_dsp.h -- small helpers the bundled modules share. Optional for your
 * own modules: nothing in the engine depends on it. */
#ifndef PK_DSP_H
#define PK_DSP_H

#include <math.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#define TINY 1e-18f /* keeps feedback paths out of slow denormal territory */

static inline float clampf(float v, float lo, float hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

#endif
