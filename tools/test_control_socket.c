// A control endpoint without a game, for tools/test_control_socket.py: one command, 4 seconds of frames.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "../runtime/control.h"

uint64_t plat_now_ns(void) { return 1; }
void rt_fatal_trace(void) { abort(); }
void control_game_frame(uint64_t frame) { (void)frame; }
void control_place_frame(void) {}
void bench_frame(void) {}
bool bench_active(void) { return false; }
void control_tp_frame(void) {}
bool assists_no_fall_damage_enabled(void) { return false; }
bool control_tp_link_pos(float pos[3]) { (void)pos; return false; }
int control_cell_player_fall_top, control_cell_player_fall_top2;
void control_cell_set(const void *c, const void *v) { (void)c; (void)v; }

static void cmd_echo(int argc, char **argv, ControlReply *r) {
    (void)argv;
    control_field_int(r, "argc", argc);
}

void control_game_init(void) {
    static const ControlCmd cmds[] = {{"echo", "", "echo", cmd_echo, 0}};
    control_register(cmds, 1);
}

int main(void) {
    control_init();
    printf("endpoint=%d\n", control_endpoint_on());
    fflush(stdout);
    if (!control_endpoint_on()) return 3;
    for (uint64_t frame = 0; frame < 400; frame++) {
        control_frame(frame);
        usleep(10000);
    }
    return 0;
}
