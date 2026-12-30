// Stands in for the lock of freedv-backend: in EasyRIG only one thread uses it.
#pragma once
#include <mutex>
using audio_spin_mutex = std::mutex;
