/* MIT. Straight RGBA8 in stored channel values. On little-endian x64 a
 * uint32_t holds bytes R,G,B,A from least to most significant. */
#ifndef CUEGRAPH_OVER_H
#define CUEGRAPH_OVER_H
#include <stddef.h>
#include <stdint.h>

typedef void (*CgBlend)(uint32_t *, const uint32_t *, const uint32_t *, size_t);

static uint32_t cg_over_pixel(uint32_t dst, uint32_t src) {
    unsigned a=src>>24, b=dst>>24, top, bottom, w, half, r, g, blue;
    if (!a) return dst; /* Preserve invisible RGB even on an empty base. */
    if (a==255 || !b) return src;
    if (b==255) {
        /* R and B occupy separate 16-bit lanes. No carry crosses lanes. */
        unsigned mask=0x00ff00ffu;
        unsigned rb=(src&mask)*a+(dst&mask)*(255-a)+0x00800080u;
        rb=((rb+((rb>>8)&mask))>>8)&mask;
        g=(((src>>8)&255)*a+((dst>>8)&255)*(255-a)+127)/255;
        return 0xff000000u | rb | (g<<8);
    }
    top=a*255;
    bottom=b*(255-a);
    w=top+bottom;
    half=w/2;
    r=((src&255)*top+(dst&255)*bottom+half)/w;
    g=(((src>>8)&255)*top+((dst>>8)&255)*bottom+half)/w;
    blue=(((src>>16)&255)*top+((dst>>16)&255)*bottom+half)/w;
    return r | (g<<8) | (blue<<16) | (((w+127)/255)<<24);
}

static void cg_blend_scalar(uint32_t *out, const uint32_t *dst,
                            const uint32_t *src, size_t count) {
    size_t i;
    for (i=0;i<count;i++) out[i]=cg_over_pixel(dst[i],src[i]);
}

#if defined(__GNUC__) && defined(__x86_64__) && !defined(__TINYC__)
#include <immintrin.h>
#define CG_AVX2 __attribute__((target("avx2")))

/* An opaque base cancels a factor of 255. The final biased sum is in
 * [128,65153], so the low 16 bits of each intermediate suffice. */
static CG_AVX2 inline __m256i cg_opaque16(__m256i d, __m256i s, __m256i a) {
    __m256i x=_mm256_sub_epi16(_mm256_slli_epi16(d,8),d);
    __m256i y=_mm256_mullo_epi16(_mm256_sub_epi16(s,d),a);
    __m256i n=_mm256_add_epi16(_mm256_add_epi16(x,y),_mm256_set1_epi16(128));
    return _mm256_mulhi_epu16(n,_mm256_set1_epi16(257));
}

/* Numerator and denominator are exact integers below 2^24. Division
 * produces a value in [0,256). A nonintegral quotient misses the next
 * integer by at least 1/65025, larger than a binary32 ULP here. Truncation
 * therefore gives the exact integer quotient. Never use fast-math. */
static CG_AVX2 inline __m256i cg_channel8(__m256i dst, __m256i src,
        __m256i bottom, __m256i top, __m256i half, __m256 denom) {
    __m256i mask=_mm256_set1_epi32(255);
    __m256i d=_mm256_mullo_epi32(_mm256_and_si256(dst,mask),bottom);
    __m256i s=_mm256_mullo_epi32(_mm256_and_si256(src,mask),top);
    __m256i n=_mm256_add_epi32(_mm256_add_epi32(d,s),half);
    return _mm256_cvttps_epi32(_mm256_div_ps(_mm256_cvtepi32_ps(n),denom));
}

static CG_AVX2 void cg_blend_avx2(uint32_t *out, const uint32_t *dst,
                                  const uint32_t *src, size_t count) {
    const __m256i amask=_mm256_set1_epi32(-16777216);
    const __m256i zero=_mm256_setzero_si256();
    const __m256i spread=_mm256_setr_epi32(0x03030303,0x07070707,0x0b0b0b0b,0x0f0f0f0f,
                                           0x03030303,0x07070707,0x0b0b0b0b,0x0f0f0f0f);
    size_t i;
    for (i=0;i+8<=count;i+=8) {
        __m256i s=_mm256_loadu_si256((const __m256i *)(src+i));
        __m256i d=_mm256_loadu_si256((const __m256i *)(dst+i));
        __m256i value;
        if (_mm256_testz_si256(s,amask)) {
            value=d;
        } else if (_mm256_testc_si256(s,amask)) {
            value=s;
        } else if (_mm256_testc_si256(d,amask)) {
            __m256i a=_mm256_shuffle_epi8(s,spread);
            __m256i lo=cg_opaque16(_mm256_unpacklo_epi8(d,zero),
                                   _mm256_unpacklo_epi8(s,zero),_mm256_unpacklo_epi8(a,zero));
            __m256i hi=cg_opaque16(_mm256_unpackhi_epi8(d,zero),
                                   _mm256_unpackhi_epi8(s,zero),_mm256_unpackhi_epi8(a,zero));
            value=_mm256_or_si256(_mm256_packus_epi16(lo,hi),amask);
        } else if (_mm256_testz_si256(d,amask)) {
            __m256i empty=_mm256_cmpeq_epi32(_mm256_srli_epi32(s,24),zero);
            value=_mm256_blendv_epi8(s,d,empty);
        } else {
            __m256i a=_mm256_srli_epi32(s,24), b=_mm256_srli_epi32(d,24);
            __m256i top=_mm256_sub_epi32(_mm256_slli_epi32(a,8),a);
            __m256i bottom=_mm256_mullo_epi16(b,_mm256_sub_epi32(_mm256_set1_epi32(255),a));
            /* For two zero alphas give the base unit weight. This yields
             * the original hidden RGB and still rounds to zero alpha. */
            bottom=_mm256_sub_epi32(bottom,_mm256_cmpeq_epi32(_mm256_or_si256(a,b),zero));
            __m256i w=_mm256_add_epi32(top,bottom), half=_mm256_srli_epi32(w,1);
            __m256 denom=_mm256_cvtepi32_ps(w);
            __m256i r=cg_channel8(d,s,bottom,top,half,denom);
            __m256i g=cg_channel8(_mm256_srli_epi32(d,8),_mm256_srli_epi32(s,8),
                                   bottom,top,half,denom);
            __m256i blue=cg_channel8(_mm256_srli_epi32(d,16),_mm256_srli_epi32(s,16),
                                      bottom,top,half,denom);
            __m256i alpha=_mm256_mulhi_epu16(_mm256_add_epi32(w,_mm256_set1_epi32(128)),
                                             _mm256_set1_epi16(257));
            value=_mm256_or_si256(_mm256_or_si256(r,_mm256_slli_epi32(g,8)),
                   _mm256_or_si256(_mm256_slli_epi32(blue,16),_mm256_slli_epi32(alpha,24)));
        }
        _mm256_storeu_si256((__m256i *)(out+i),value);
    }
    cg_blend_scalar(out+i,dst+i,src+i,count-i);
}
#endif

static CgBlend cg_select_blend(void) {
#ifdef CG_AVX2
    if (__builtin_cpu_supports("avx2")) return cg_blend_avx2;
#endif
    return cg_blend_scalar;
}

/* The first pair always overwrites every output pixel. Subsequent passes
 * work in short tiles so intermediate layers stay in the data cache. */
static void cg_over(CgBlend blend, uint32_t *out, const uint32_t *const *planes,
                    size_t count, size_t pixels) {
    size_t start, n, k;
    for (start=0;start<pixels;start+=n) {
        n=pixels-start;
        if (count>2 && n>2048) n=2048;
        blend(out+start,planes[0]+start,planes[1]+start,n);
        for (k=2;k<count;k++) blend(out+start,out+start,planes[k]+start,n);
    }
}
#endif
