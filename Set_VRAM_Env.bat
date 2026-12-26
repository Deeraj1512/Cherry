@echo off
REM ============================================================
REM  Set_VRAM_Env.bat - Section 7.4 VRAM/efficiency pack
REM  Run ONCE (double-click), then reboot or restart Ollama.
REM  Steady-state target on the RTX 3050: qwen2.5:3b Q4_K_M
REM  @ 8k ctx (q8_0 KV) is about 2.2-2.5 GiB, total <= ~3.1 GiB.
REM ============================================================
setx OLLAMA_FLASH_ATTENTION 1
setx OLLAMA_KV_CACHE_TYPE q8_0
setx OLLAMA_NUM_PARALLEL 1
setx OLLAMA_MAX_LOADED_MODELS 1
echo.
echo Done - reboot (or restart Ollama) to apply.
pause
