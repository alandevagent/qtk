# fuzzme

A record parser with one planted bug, to try `qtk fuzz`. Build it with the AFL++ compiler
wrapper for QNX from [aflplusplus-qnx](https://github.com/alandevagent/aflplusplus-qnx), with
AddressSanitizer:

```sh
source ~/qnx800/qnxsdp-env.sh
AFL_USE_ASAN=1 /path/to/aflplusplus-qnx/out/qnx-x86_64/host/bin/afl-qcc -O1 -g -fsanitize=fuzzer \
  -o fuzzme fuzzme.c
qtk fuzz fuzzme --afl-fuzz /path/to/aflplusplus-qnx/out/qnx-x86_64/target/bin/afl-fuzz \
  --seeds seeds --time 60
```

`qtk fuzz` exits 1 and reports a `stack-buffer-overflow WRITE` in `parse (fuzzme.c:26)`.
