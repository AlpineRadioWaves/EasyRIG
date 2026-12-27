/* Prints all rotators that Hamlib knows. rotctl opens some models before it shows their abilities, so it cannot be used. */
#include <hamlib/rotator.h>
#include <stdio.h>

static int show(const struct rot_caps *c, void *unused)
{
    printf("%d\t%s\t%s\t%s\t%g\t%g\t%d\t%d\t%d\n", (int) c->rot_model, c->mfg_name, c->model_name, rig_strstatus(c->status),
           (double) c->min_az, (double) c->max_az, c->serial_rate_max, c->set_position != NULL, c->port_type == RIG_PORT_SERIAL);
    return 1;
}

int main(void)
{
    rig_set_debug(RIG_DEBUG_NONE);
    rot_load_all_backends();
    return rot_list_foreach(show, NULL) == RIG_OK ? 0 : 1;
}
