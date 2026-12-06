/* vgm_render.c: render a game-music rip (SPC, NSF, GBS, VGM, ... anything libgme plays) to raw 16-bit mono PCM, with
   chosen voices muted, so a converted score can be checked against the sound the game's own sound chip makes.
   Usage: vgm_render <file> <out.raw> <seconds> [mute mask] [track] [rate]
   mute mask: bit n set mutes voice n (an SPC has 8 voices: 0xFE plays voice 0 alone). Prints "voices N".
   Build against libgme (game-music-emu, LGPL 2.1+), e.g. with MinGW and a static libgme:
     gcc -O2 vgm_render.c -I<gme-src>/gme -L<gme-build>/gme -lgme -lstdc++ -static -o vgm_render.exe
   (README.md, Building the tools, has the whole recipe.)                                                          */
#include <stdio.h>
#include <stdlib.h>
#include "gme.h"

int main(int argc, char **argv) {
    if (argc < 4) { fprintf(stderr, "usage: vgm_render file out.raw seconds [mutemask] [track] [rate]\n"); return 2; }
    int rate = argc > 6 ? atoi(argv[6]) : 32000;
    int mask = argc > 4 ? (int)strtol(argv[4], NULL, 0) : 0;
    int track = argc > 5 ? atoi(argv[5]) : 0;
    double secs = atof(argv[3]);
    Music_Emu *emu;
    gme_err_t err = gme_open_file(argv[1], &emu, rate);
    if (err) { fprintf(stderr, "open: %s\n", err); return 1; }
    gme_ignore_silence(emu, 1);
    gme_set_stereo_depth(emu, 0.0);
    err = gme_start_track(emu, track);
    if (err) { fprintf(stderr, "start: %s\n", err); return 1; }
    gme_mute_voices(emu, mask);
    printf("voices %d\n", gme_voice_count(emu));
    FILE *f = fopen(argv[2], "wb");
    if (!f) { fprintf(stderr, "cannot write %s\n", argv[2]); return 1; }
    long total = (long)(secs * rate);
    short buf[2 * 4096], mono[4096];
    while (total > 0) {
        int n = total < 4096 ? (int)total : 4096;
        err = gme_play(emu, 2 * n, buf);
        if (err) { fprintf(stderr, "play: %s\n", err); break; }
        for (int i = 0; i < n; i++) mono[i] = (short)(((int)buf[2 * i] + buf[2 * i + 1]) / 2);
        fwrite(mono, sizeof(short), n, f);
        total -= n;
    }
    fclose(f);
    gme_delete(emu);
    return 0;
}
