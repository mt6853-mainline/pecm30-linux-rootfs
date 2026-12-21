#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>

#define ARRAY_SIZE(values) (sizeof(values) / sizeof((values)[0]))
#define GFP_KERNEL 0
#define SNDRV_PCM_INFO_INTERLEAVED 1
#define SNDRV_PCM_INFO_MMAP 2
#define SNDRV_PCM_INFO_MMAP_VALID 4
#define SNDRV_PCM_INFO_NO_PERIOD_WAKEUP 8
#define SNDRV_PCM_HW_PARAM_PERIODS 0
#define SNDRV_PCM_RATE_8000 1
#define SNDRV_PCM_RATE_16000 2
#define SNDRV_PCM_RATE_32000 4
#define SNDRV_PCM_RATE_48000 8
#define SNDRV_PCM_FMTBIT_S16_LE 1
#define SNDRV_PCM_FMTBIT_S24_LE 2
#define SNDRV_PCM_FMTBIT_S32_LE 4
#define MTK_ALIGN_16BYTES(value) ((value) & (((1ULL << 40) - 1) & ~15ULL))
#define dev_err(device, ...) ((void) (device))

typedef unsigned long snd_pcm_uframes_t;

struct device_node { bool mt6853; };
struct device { struct device_node *of_node; };
struct regmap { unsigned int unused; };
struct list_head { unsigned int unused; };
struct snd_pcm_runtime { unsigned int frame_bytes; };
struct snd_soc_dai { int id; };
struct snd_soc_pcm_runtime { struct snd_soc_dai *cpu; };
struct snd_pcm_substream {
    struct snd_pcm_runtime *runtime;
    struct snd_soc_pcm_runtime *rtd;
};
struct snd_pcm_hardware {
    unsigned int info, period_bytes_min, period_bytes_max, periods_min, periods_max, buffer_bytes_max;
};
struct snd_soc_dapm_route { const char *sink, *control, *source; };
struct snd_soc_dai_ops {
    int (*startup)(struct snd_pcm_substream *, struct snd_soc_dai *);
};
struct snd_soc_pcm_stream {
    const char *stream_name;
    unsigned int channels_min, channels_max, rates, formats;
};
struct snd_soc_dai_driver {
    const char *name;
    int id;
    struct snd_soc_pcm_stream playback, capture;
    const struct snd_soc_dai_ops *ops;
    unsigned int symmetric_rate, symmetric_sample_bits;
};
struct mtk_base_afe_dai {
    struct list_head list;
    struct snd_soc_dai_driver *dai_drivers;
    unsigned int num_dai_drivers;
    const struct snd_soc_dapm_route *dapm_routes;
    unsigned int num_dapm_routes;
};
struct mtk_base_memif_data {
    int reg_ofs_cur, reg_ofs_cur_msb, reg_ofs_base, reg_ofs_base_msb;
};
struct mtk_base_afe_memif { const struct mtk_base_memif_data *data; };
struct mtk_base_afe {
    struct device *dev;
    struct list_head sub_dais;
    struct mtk_base_afe_memif *memif;
    int memif_size;
    struct regmap *regmap;
};
struct snd_soc_component { struct mtk_base_afe *afe; };

static struct {
    int hw_error, constraint_error, read_error;
    unsigned int constraints, reads, registrations;
    bool allocation_failure;
    void *allocation;
    struct mtk_base_afe_dai *registered;
    const struct snd_pcm_hardware *hardware;
} environment;

static int snd_soc_set_runtime_hwparams(struct snd_pcm_substream *substream, const struct snd_pcm_hardware *hardware)
{
    environment.hardware = hardware;
    return environment.hw_error;
}

static int snd_pcm_hw_constraint_integer(struct snd_pcm_runtime *runtime, int parameter)
{
    assert(parameter == SNDRV_PCM_HW_PARAM_PERIODS);
    environment.constraints++;
    return environment.constraint_error;
}

static bool of_device_is_compatible(const struct device_node *node, const char *compatible)
{
    return node && node->mt6853 && !strcmp(compatible, "mediatek,mt6853-audio");
}

static void *devm_kzalloc(struct device *device, size_t size, int flags)
{
    if (environment.allocation_failure)
        return NULL;
    assert(!environment.allocation);
    environment.allocation = calloc(1, size);
    return environment.allocation;
}

static void list_add(struct list_head *entry, struct list_head *head)
{
    environment.registrations++;
    environment.registered = (struct mtk_base_afe_dai *)((char *)entry - offsetof(struct mtk_base_afe_dai, list));
}

static struct snd_soc_pcm_runtime *snd_soc_substream_to_rtd(struct snd_pcm_substream *substream)
{
    return substream->rtd;
}

static struct mtk_base_afe *snd_soc_component_get_drvdata(struct snd_soc_component *component)
{
    return component->afe;
}

static struct snd_soc_dai *snd_soc_rtd_to_cpu(struct snd_soc_pcm_runtime *rtd, unsigned int index)
{
    assert(index == 0);
    return rtd->cpu;
}

static int regmap_read(struct regmap *regmap, unsigned int offset, unsigned int *value)
{
    environment.reads++;
    if (environment.read_error)
        return environment.read_error;
    assert(offset == 1 || offset == 2);
    *value = offset == 1 ? 0x1100 : 0x1000;
    return 0;
}

static snd_pcm_uframes_t bytes_to_frames(struct snd_pcm_runtime *runtime, ssize_t bytes)
{
    return bytes / runtime->frame_bytes;
}

#include "speech-actual.inc"
#include "pointer-actual.inc"

static void reset(void)
{
    free(environment.allocation);
    memset(&environment, 0, sizeof(environment));
}

static void test_startup(void)
{
    struct snd_pcm_runtime runtime = { .frame_bytes = 4 };
    struct snd_pcm_substream substream = { .runtime = &runtime };
    struct snd_soc_dai dai = { .id = MT8192_DAI_HOSTLESS_SPEECH };

    reset();
    assert(!mt6853_speech_startup(&substream, &dai));
    assert(environment.hardware == &mt6853_speech_hardware);
    assert(environment.hardware->info & SNDRV_PCM_INFO_NO_PERIOD_WAKEUP);
    assert(environment.constraints == 1);
    reset();
    environment.hw_error = -EINVAL;
    assert(mt6853_speech_startup(&substream, &dai) == -EINVAL);
    assert(!environment.constraints);
    reset();
    environment.constraint_error = -EINVAL;
    assert(mt6853_speech_startup(&substream, &dai) == -EINVAL);
}

static void test_platform_gate_and_driver(void)
{
    struct device_node node = { .mt6853 = false };
    struct device device = { .of_node = &node };
    struct mtk_base_afe afe = { .dev = &device };
    struct snd_soc_dai_driver *driver;

    reset();
    assert(!mt8192_dai_speech_register(&afe));
    assert(!environment.registrations && !environment.allocation);
    node.mt6853 = true;
    environment.allocation_failure = true;
    assert(mt8192_dai_speech_register(&afe) == -ENOMEM);
    assert(!environment.registrations);
    environment.allocation_failure = false;
    assert(!mt8192_dai_speech_register(&afe));
    assert(environment.registrations == 1);
    assert(environment.registered->num_dai_drivers == 1);
    assert(environment.registered->num_dapm_routes == 16);
    driver = environment.registered->dai_drivers;
    assert(driver->id == MT8192_DAI_HOSTLESS_SPEECH);
    assert(driver->id >= MT8192_MEMIF_NUM);
    assert(driver->playback.rates == MTK_PCM_RATES);
    assert(driver->capture.rates == MTK_PCM_RATES);
    assert(driver->playback.channels_min == 1 && driver->playback.channels_max == 2);
    assert(driver->ops->startup == mt6853_speech_startup);
}

static void test_hostless_and_invalid_pointer_safety(void)
{
    struct mtk_base_afe_memif memif[MT8192_MEMIF_NUM] = { 0 };
    struct mtk_base_afe afe = { .memif = memif, .memif_size = MT8192_MEMIF_NUM };
    struct snd_soc_component component = { .afe = &afe };
    struct snd_soc_dai dai;
    struct snd_soc_pcm_runtime rtd = { .cpu = &dai };
    struct snd_pcm_runtime runtime = { .frame_bytes = 4 };
    struct snd_pcm_substream substream = { .runtime = &runtime, .rtd = &rtd };
    const int invalid[] = { -1, MT8192_MEMIF_NUM, MT8192_DAI_HOSTLESS_SPEECH, INT32_MAX };

    reset();
    for (size_t index = 0; index < ARRAY_SIZE(invalid); index++) {
        dai.id = invalid[index];
        assert(!mtk_afe_pcm_pointer(&component, &substream));
    }
    afe.memif_size = 0;
    afe.memif = NULL;
    dai.id = 0;
    assert(!mtk_afe_pcm_pointer(&component, &substream));
    assert(!environment.reads);
}

static void test_media_pointer_is_unchanged(void)
{
    const struct mtk_base_memif_data data = { .reg_ofs_cur = 1, .reg_ofs_base = 2 };
    struct mtk_base_afe_memif memif = { .data = &data };
    struct mtk_base_afe afe = { .memif = &memif, .memif_size = 1 };
    struct snd_soc_component component = { .afe = &afe };
    struct snd_soc_dai dai = { .id = 0 };
    struct snd_soc_pcm_runtime rtd = { .cpu = &dai };
    struct snd_pcm_runtime runtime = { .frame_bytes = 4 };
    struct snd_pcm_substream substream = { .runtime = &runtime, .rtd = &rtd };

    reset();
    assert(mtk_afe_pcm_pointer(&component, &substream) == 64);
    assert(environment.reads == 2);
    environment.reads = 0;
    environment.read_error = -EIO;
    assert(!mtk_afe_pcm_pointer(&component, &substream));
    assert(environment.reads == 1);
}

int main(void)
{
    test_startup();
    test_platform_gate_and_driver();
    test_hostless_and_invalid_pointer_safety();
    test_media_pointer_is_unchanged();
    reset();
    puts("Actual hostless startup, platform registration and pointer callbacks: 4 groups passed; no ALSA or modem access.");
    return 0;
}
