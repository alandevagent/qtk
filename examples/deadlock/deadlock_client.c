/* The client half of the message-passing deadlock; see deadlock_server.c.
 * Started by deadlock_server as: deadlock_client <server pid> <server chid> [seconds]
 */
#include <stdio.h>
#include <stdlib.h>
#include <sys/neutrino.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc < 3) {
        fprintf(stderr, "usage: %s <server pid> <server chid> [seconds]\n", argv[0]);
        return 2;
    }
    alarm((unsigned)atoi(argc > 3 ? argv[3] : "60"));

    /* The channel the server may call back on. Nothing ever receives on it. */
    int callback_chid = ChannelCreate(0);
    int coid = ConnectAttach(0, atoi(argv[1]), atoi(argv[2]), _NTO_SIDE_CHANNEL, 0);
    if (callback_chid == -1 || coid == -1) {
        perror("ChannelCreate/ConnectAttach");
        return 1;
    }
    int reply;
    MsgSend(coid, &callback_chid, sizeof callback_chid, &reply, sizeof reply);
    return 0;
}
