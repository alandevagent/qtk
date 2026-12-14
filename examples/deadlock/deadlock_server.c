/* A deadlock through QNX message passing, for trying `qtk ps --blocked`.
 *
 * deadlock_server starts deadlock_client and waits for its request. The client sends the
 * request and waits for the reply (REPLY-blocked on the server). While handling the request,
 * the server sends a message back to the client (SEND-blocked on the client). The client
 * cannot receive it, because it is waiting for the reply, so neither can continue.
 *
 * Usage: deadlock_server /path/to/deadlock_client [seconds]
 * Both processes end by themselves after `seconds` (default 60).
 */
#include <errno.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <unistd.h>

extern char **environ;

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "usage: %s /path/to/deadlock_client [seconds]\n", argv[0]);
        return 2;
    }
    const char *seconds = argc > 2 ? argv[2] : "60";
    alarm((unsigned)atoi(seconds));

    int chid = ChannelCreate(0);
    if (chid == -1) {
        perror("ChannelCreate");
        return 1;
    }

    char pid_arg[16], chid_arg[16];
    snprintf(pid_arg, sizeof pid_arg, "%d", (int)getpid());
    snprintf(chid_arg, sizeof chid_arg, "%d", chid);
    char *child_argv[] = {argv[1], pid_arg, chid_arg, (char *)seconds, NULL};
    pid_t client;
    int err = posix_spawn(&client, argv[1], NULL, NULL, child_argv, environ);
    if (err != 0) {
        fprintf(stderr, "posix_spawn %s: %s\n", argv[1], strerror(err));
        return 1;
    }

    /* The request carries the channel the client wants to be called back on. */
    int callback_chid;
    struct _msg_info info;
    if (MsgReceive(chid, &callback_chid, sizeof callback_chid, &info) == -1) {
        perror("MsgReceive");
        return 1;
    }
    printf("server %d: request from client %d, calling it back before replying\n",
           (int)getpid(), (int)info.pid);
    fflush(stdout);

    int coid = ConnectAttach(0, info.pid, callback_chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) {
        perror("ConnectAttach");
        return 1;
    }
    /* The bug: a server sending to its own client. The client never receives this. */
    int event = 1, answer;
    MsgSend(coid, &event, sizeof event, &answer, sizeof answer);
    return 0;
}
