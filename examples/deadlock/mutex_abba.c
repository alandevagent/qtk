/* Two threads that take two mutexes in opposite order, for trying `qtk ps --blocked`.
 * Each holds one mutex and waits for the other's, so neither can continue.
 * Usage: mutex_abba [seconds]   (ends by itself after `seconds`, default 60)
 */
#include <pthread.h>
#include <stdlib.h>
#include <unistd.h>

static pthread_mutex_t a = PTHREAD_MUTEX_INITIALIZER, b = PTHREAD_MUTEX_INITIALIZER;
static pthread_barrier_t both_hold_one;

static void *worker(void *arg)
{
    (void)arg;
    pthread_mutex_lock(&b);
    pthread_barrier_wait(&both_hold_one);
    pthread_mutex_lock(&a);
    return NULL;
}

int main(int argc, char **argv)
{
    alarm((unsigned)atoi(argc > 1 ? argv[1] : "60"));
    pthread_barrier_init(&both_hold_one, NULL, 2);
    pthread_t t;
    pthread_create(&t, NULL, worker, NULL);
    pthread_mutex_lock(&a);
    pthread_barrier_wait(&both_hold_one);
    pthread_mutex_lock(&b);
    return 0;
}
