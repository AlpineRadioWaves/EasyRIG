// The bridge between the modem of JS8Call and EasyRIG. build.sh puts this behind the decoder and the encoder, so it sees their insides.

EasyRigCategory const &decoder_js8() {
    static EasyRigCategory quiet;
    return quiet;
}

struct dec_data dec_data;
struct specData specData;
std::mutex fftw_mutex;

struct Found {
    int snr, type;
    float dt, hz, quality;
    char text[16];
};

namespace {
template <typename Mode>
int decodeWith(int const *range, Found *out, int most) {
    // Not everything in it is set before it is read. JS8Call never notices, because there the memory happens to be empty.
    alignas(64) static unsigned char room[sizeof(DecodeMode<Mode>)];
    static auto *const decode = new (room) DecodeMode<Mode>;
    int count = 0;
    dec_data.params = {};
    dec_data.params.nfa = range[0];
    dec_data.params.nfb = range[1];
    dec_data.params.nfqso = range[2];
    (*decode)(dec_data, 0, std::min(range[3], int(Mode::NMAX)), [&](JS8::Event::Variant const &event) {
        auto const *found = std::get_if<JS8::Event::Decoded>(&event);
        if (!found || count >= most)
            return;
        auto &here = out[count++];
        here = {found->snr, found->type, found->xdt, found->frequency, found->quality, {}};
        std::strncpy(here.text, found->data.c_str(), sizeof here.text - 1);
    }, nullptr);
    return count;
}
} // namespace

extern "C" {
/** Reads one period at 12000 samples per second. mode as in JS8Call: 0 normal, 1 fast, 2 turbo, 4 slow, 8 ultra. Returns how many frames were found. */
__attribute__((visibility("default"))) int easyrig_js8_decode(int mode, short const *sound, int size, int low, int high, int near, Found *out, int most) {
    size = std::min(size, JS8_RX_SAMPLE_SIZE);
    std::copy_n(sound, size, dec_data.d2);
    int const range[] = {low, high, near, size};
    try {
        switch (mode) {
        case 0: return decodeWith<ModeA>(range, out, most);
        case 1: return decodeWith<ModeB>(range, out, most);
        case 2: return decodeWith<ModeC>(range, out, most);
        case 4: return decodeWith<ModeE>(range, out, most);
        case 8: return decodeWith<ModeI>(range, out, most);
        }
    } catch (std::exception const &) {
    }
    return -1;
}

/** 12 characters become 79 tones from 0 to 7. */
__attribute__((visibility("default"))) int easyrig_js8_encode(int mode, int type, char const *text, int *tones) {
    try {
        JS8::encode(type, JS8::Costas::array(mode ? JS8::Costas::Type::MODIFIED : JS8::Costas::Type::ORIGINAL), text, tones);
        return 0;
    } catch (std::exception const &) {
        return -1;
    }
}
}
