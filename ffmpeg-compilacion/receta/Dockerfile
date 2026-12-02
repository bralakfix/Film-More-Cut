FROM ghcr.io/btbn/ffmpeg-builds/base-win64:latest@sha256:4e953757f189eca1bd70a29831af35a0d7b6f5c783939179fabafff64ea82f0d AS base-layer
ENV TARGET=win64 VARIANT=editoria REPO=btbn/ffmpeg-builds ADDINS_STR=8.1 FFVER=801
COPY --link util/run_stage.sh /usr/bin/run_stage
FROM base-layer AS stage-layer
RUN wineboot --init && while pgrep -x wineserver >/dev/null; do sleep 1; done
FROM stage-layer AS mingw
ENV SELF="scripts.d/10-mingw.sh" STAGENAME="10-mingw"
RUN --network=none --mount=src=scripts.d/10-mingw.sh,dst=/stage.sh --mount=src=.cache/downloads/10-mingw_4a5947515b3202347fc7a8634b92a4da4c0981c56f574cc19d1b5ae025802126.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS mingw-std-threads
ENV SELF="scripts.d/10-mingw-std-threads.sh" STAGENAME="10-mingw-std-threads"
RUN --network=none --mount=src=scripts.d/10-mingw-std-threads.sh,dst=/stage.sh --mount=src=.cache/downloads/10-mingw-std-threads_f6fe5dc5a067e90cd8b37a748b33962ac2eb09f3b486b287265803070dbf02d2.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS base
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/15-base.sh" STAGENAME="15-base"
FROM stage-layer AS amf
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-amf.sh" STAGENAME="50-amf"
RUN --network=none --mount=src=scripts.d/50-amf.sh,dst=/stage.sh --mount=src=.cache/downloads/50-amf_7c25b9629d2f3a45b07d6701c869180793da062cf1cedbda5d281768afdb6cf0.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS dav1d
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-dav1d.sh" STAGENAME="50-dav1d"
RUN --network=none --mount=src=scripts.d/50-dav1d.sh,dst=/stage.sh --mount=src=.cache/downloads/50-dav1d_289ebd1742c2ee56189cd4064c2a059c9289918f8a99c32140e72aa47d2ab690.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS ffnvcodec
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-ffnvcodec.sh" STAGENAME="50-ffnvcodec"
RUN --network=none --mount=src=scripts.d/50-ffnvcodec.sh,dst=/stage.sh --mount=src=.cache/downloads/50-ffnvcodec_ef2a38b483abf36f56dfe74a3ab3909ef01360a01619123b6a4cfac4eece7e28.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS fftw3
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/25-fftw3.sh" STAGENAME="25-fftw3"
RUN --network=none --mount=src=scripts.d/25-fftw3.sh,dst=/stage.sh --mount=src=.cache/downloads/25-fftw3_f590d55efb2139d10bea09f7f3542f648290d35fc2ecb3122d6896bf2af049e3.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS fribidi
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/25-fribidi.sh" STAGENAME="25-fribidi"
RUN --network=none --mount=src=scripts.d/25-fribidi.sh,dst=/stage.sh --mount=src=.cache/downloads/25-fribidi_a9c156a32e2270c78ca34f8bfd98b17b8669e2d809cc9a9c5f6d1c063c644f1e.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libffi
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/45-libffi.sh" STAGENAME="45-libffi"
RUN --network=none --mount=src=scripts.d/45-libffi.sh,dst=/stage.sh --mount=src=.cache/downloads/45-libffi_4926a5ddb533e7af1ceb6847462394f09f68adb6ad0e7ec5408d79e5ab3fe73a.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libiconv
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/20-libiconv.sh" STAGENAME="20-libiconv"
RUN --network=none --mount=src=scripts.d/20-libiconv.sh,dst=/stage.sh --mount=src=.cache/downloads/20-libiconv_d305d67ced0587cd182ccb111e5b58aa20270faf665afb5444c0fbaed0762844.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libopus
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-libopus.sh" STAGENAME="50-libopus"
RUN --network=none --mount=src=scripts.d/50-libopus.sh,dst=/stage.sh --mount=src=.cache/downloads/50-libopus_a188c018d9bc2b808f76091aaf419e1c910d45c8e477f131ff5c25cd614b4252.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libsamplerate
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/45-libsamplerate.sh" STAGENAME="45-libsamplerate"
RUN --network=none --mount=src=scripts.d/45-libsamplerate.sh,dst=/stage.sh --mount=src=.cache/downloads/45-libsamplerate_0810498d6a2fa7146ea7d224b33501c0e4ea37740e12902f1ffa9ab432f4213c.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libunibreak
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/45-libunibreak.sh" STAGENAME="45-libunibreak"
RUN --network=none --mount=src=scripts.d/45-libunibreak.sh,dst=/stage.sh --mount=src=.cache/downloads/45-libunibreak_e861a261ce25cfd0ba5db1e70cbdc0c0eb8ea42a4e1bb3443c928e9604315d37.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libvpx
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-libvpx.sh" STAGENAME="50-libvpx"
RUN --network=none --mount=src=scripts.d/50-libvpx.sh,dst=/stage.sh --mount=src=.cache/downloads/50-libvpx_66163f7ac0c48afe3d2318e764e53fcf97fff72e44b32a57727302baff6bd899.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS onevpl
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-onevpl.sh" STAGENAME="50-onevpl"
RUN --network=none --mount=src=scripts.d/50-onevpl.sh,dst=/stage.sh --mount=src=.cache/downloads/50-onevpl_c67accd07bdf24795034753f097eec4331f1a1174ce643cf5bcf94cb26ddd5e4.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS pcre2
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/45-pcre2.sh" STAGENAME="45-pcre2"
RUN --network=none --mount=src=scripts.d/45-pcre2.sh,dst=/stage.sh --mount=src=.cache/downloads/45-pcre2_8f18f3d355cedfce208fb5a70fbe344e39dc7f54fc1825128dc862c6d97be0e7.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS pixman
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/45-pixman.sh" STAGENAME="45-pixman"
RUN --network=none --mount=src=scripts.d/45-pixman.sh,dst=/stage.sh --mount=src=.cache/downloads/45-pixman_ffb8f7552f1012347d02eb8fe976cbc9c3bc79e42df005f8c7389b8379ce581c.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS snappy
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-snappy.sh" STAGENAME="50-snappy"
RUN --network=none --mount=src=scripts.d/50-snappy.sh,dst=/stage.sh --mount=src=.cache/downloads/50-snappy_8e53b9981df8ab90cbd88fd1dd2e976bf99f9b13e069ada011d6fcb5fd4a1dec.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS vidstab
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-vidstab.sh" STAGENAME="50-vidstab"
RUN --network=none --mount=src=scripts.d/50-vidstab.sh,dst=/stage.sh --mount=src=.cache/downloads/50-vidstab_4775a069821691e584b2eb878047d58081f140d98fc8d3c759766f099723179e.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS x264
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-x264.sh" STAGENAME="50-x264"
RUN --network=none --mount=src=scripts.d/50-x264.sh,dst=/stage.sh --mount=src=.cache/downloads/50-x264_7aee4cf46b7c0eff1a5ad3d23ae43a29562065ef2866a4a883d7ad2db0fb755d.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS x265
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-x265.sh" STAGENAME="50-x265"
RUN --network=none --mount=src=scripts.d/50-x265.sh,dst=/stage.sh --mount=src=.cache/downloads/50-x265_b37b40782670703ea27b2ac7c6b8a4d89f6753cc82f1a6fea29fa60d9fa6b435.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS zimg
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-zimg.sh" STAGENAME="50-zimg"
RUN --network=none --mount=src=scripts.d/50-zimg.sh,dst=/stage.sh --mount=src=.cache/downloads/50-zimg_7ac9b5905a13db62bae8b61a2a7b3806f25a5f3e173cc0c6c79edf9f38d8b437.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS zlib
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/20-zlib.sh" STAGENAME="20-zlib"
RUN --network=none --mount=src=scripts.d/20-zlib.sh,dst=/stage.sh --mount=src=.cache/downloads/20-zlib_bf2e5201ff9a94837b6910b9c13a9cdd9d2d5934f12ac9f32eda1538d1fcde49.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libmp3lame
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libiconv $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-libmp3lame.sh" STAGENAME="50-libmp3lame"
RUN --network=none --mount=src=scripts.d/50-libmp3lame.sh,dst=/stage.sh --mount=src=.cache/downloads/50-libmp3lame_53b8bea5c8c8e8f4284a83912b2208082e5f7e0abce7f205c02dfea85bc13dd3.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libpng
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=zlib $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/25-libpng.sh" STAGENAME="25-libpng"
RUN --network=none --mount=src=scripts.d/25-libpng.sh,dst=/stage.sh --mount=src=.cache/downloads/25-libpng_b948a48a853c9c7e1727e7244e4f21554dae18b83ce7f00e8a5421c0e907b73b.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libxml2
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libiconv $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/25-libxml2.sh" STAGENAME="25-libxml2"
RUN --network=none --mount=src=scripts.d/25-libxml2.sh,dst=/stage.sh --mount=src=.cache/downloads/25-libxml2_dddeb5d5d186abb11e5f3a0c2d05938fcdb6348804e56c03a7f06263620cdc83.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS rubberband
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=fftw3 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libsamplerate $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-rubberband.sh" STAGENAME="50-rubberband"
RUN --network=none --mount=src=scripts.d/50-rubberband.sh,dst=/stage.sh --mount=src=.cache/downloads/50-rubberband_5d3ca7b4a1f4c07ead3f23ba9c7a3736384a9394a34e41bf70a78075e0ed9593.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS xz
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libiconv $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/25-xz.sh" STAGENAME="25-xz"
RUN --network=none --mount=src=scripts.d/25-xz.sh,dst=/stage.sh --mount=src=.cache/downloads/25-xz_b47aea19d87bc74ee9a1ba179e240b0c2998eed272c980ba9065827d8cfb0276.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS fonts
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libiconv $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libxml2 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/45-fonts/25-freetype.sh" STAGENAME="25-freetype"
RUN --network=none --mount=src=scripts.d/45-fonts/25-freetype.sh,dst=/stage.sh --mount=src=.cache/downloads/25-freetype_723dcd8fdb6c4e9af8dfc004f5114c10437e0255b978df0129c51d836f7758cf.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
ENV SELF="scripts.d/45-fonts/35-fontconfig.sh" STAGENAME="35-fontconfig"
RUN --network=none --mount=src=scripts.d/45-fonts/35-fontconfig.sh,dst=/stage.sh --mount=src=.cache/downloads/35-fontconfig_ce2e0916ca408e9567ab57c27be06a7166a9f9a3da902c751fef1bbb969f6a1a.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
ENV SELF="scripts.d/45-fonts/45-harfbuzz.sh" STAGENAME="45-harfbuzz"
RUN --network=none --mount=src=scripts.d/45-fonts/45-harfbuzz.sh,dst=/stage.sh --mount=src=.cache/downloads/45-harfbuzz_23f9e500f00621c247219aacc18850d66d1ac0e974cb33a1423055284aceb5e3.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
ENV SELF="scripts.d/45-fonts/50-freetype.sh" STAGENAME="50-freetype"
RUN --network=none --mount=src=scripts.d/45-fonts/50-freetype.sh,dst=/stage.sh --mount=src=.cache/downloads/50-freetype_723dcd8fdb6c4e9af8dfc004f5114c10437e0255b978df0129c51d836f7758cf.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS libass
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libiconv $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libxml2 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=fonts $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=fribidi $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libunibreak $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-libass.sh" STAGENAME="50-libass"
RUN --network=none --mount=src=scripts.d/50-libass.sh,dst=/stage.sh --mount=src=.cache/downloads/50-libass_8d32f6ca9b508226966e8a676c7e47ed5a6ad66bd2caab05a6738c80d45feaab.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM stage-layer AS librsvg
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libiconv $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libxml2 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=zlib $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=dav1d $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=fonts $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=fribidi $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libffi $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libpng $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=pcre2 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=pixman $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
ENV SELF="scripts.d/50-librsvg/10-glib.sh" STAGENAME="10-glib"
RUN --network=none --mount=src=scripts.d/50-librsvg/10-glib.sh,dst=/stage.sh --mount=src=.cache/downloads/10-glib_5402d13c8cec3808b3aeedfebf49bf0062a14163059573ff9a30fe5add2b473a.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
ENV SELF="scripts.d/50-librsvg/20-cairo.sh" STAGENAME="20-cairo"
RUN --network=none --mount=src=scripts.d/50-librsvg/20-cairo.sh,dst=/stage.sh --mount=src=.cache/downloads/20-cairo_b460be039dc49e1a252ad8a1ed08863785f51cdb1156ceb585ca590d4f98beea.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
ENV SELF="scripts.d/50-librsvg/30-pango.sh" STAGENAME="30-pango"
RUN --network=none --mount=src=scripts.d/50-librsvg/30-pango.sh,dst=/stage.sh --mount=src=.cache/downloads/30-pango_fa28105e276f1fc77de3a3231765da71db0cf4b93c57adba61921bcb240e30d7.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
ENV SELF="scripts.d/50-librsvg/99-librsvg.sh" STAGENAME="99-librsvg"
RUN --network=none --mount=src=scripts.d/50-librsvg/99-librsvg.sh,dst=/stage.sh --mount=src=.cache/downloads/99-librsvg_20412ad6b5a08e06a6b2f15951458980805d4c0f40b762745e4c2575169a8c3c.tar.xz,dst=/cache.tar.xz run_stage /stage.sh
FROM base-layer AS combine-layer
COPY --link --from=mingw /opt/mingw/. /
COPY --link --from=mingw /opt/mingw/. /opt/mingw
COPY --link --from=mingw-std-threads $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libiconv $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libxml2 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=fonts $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=fribidi $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libunibreak $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=zlib $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=dav1d $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libffi $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libpng $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=pcre2 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=pixman $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=fftw3 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libsamplerate $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=xz $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=amf $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=ffnvcodec $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libass $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libmp3lame $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libopus $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=librsvg $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=libvpx $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=onevpl $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=rubberband $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=snappy $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=vidstab $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=x264 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=x265 $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
COPY --link --from=zimg $FFBUILD_DESTPREFIX/. $FFBUILD_PREFIX
FROM base-layer
COPY --link --from=combine-layer $FFBUILD_PREFIX/. $FFBUILD_PREFIX
COPY --link --from=combine-layer /opt/mingw/. /
ENV \
    FF_CONFIGURE="--enable-gpl --enable-version3 --disable-debug --disable-network --disable-schannel --disable-ffplay --disable-indevs --enable-indev=lavfi --disable-outdevs --disable-vulkan --disable-opencl --disable-cuda-llvm --disable-vaapi --enable-libx264 --enable-libx265 --enable-libvpx --enable-libopus --enable-libmp3lame --enable-libass --enable-libfreetype --enable-libharfbuzz --enable-libfribidi --enable-fontconfig --enable-libvidstab --enable-librubberband --enable-libzimg --enable-libdav1d --enable-librsvg --enable-libsnappy --enable-ffnvcodec --enable-nvenc --enable-amf --enable-libvpl --enable-zlib --enable-lzma --enable-iconv --disable-libzvbi --disable-libaribb24 --disable-libaribcaption --disable-libjxl --disable-demuxer=dash --disable-demuxer=imf --disable-w32threads --enable-pthreads --enable-iconv --enable-libxml2 --enable-fontconfig --enable-libharfbuzz --enable-libfreetype --enable-libfribidi --enable-zlib --enable-libdav1d --enable-lzma --enable-amf --enable-ffnvcodec --disable-cuda-llvm --enable-libass --enable-libmp3lame --enable-libopus --enable-librsvg --enable-libvpx --enable-libvpl --enable-librubberband --enable-libsnappy --enable-libvidstab --enable-libx264 --enable-libx265 --enable-libzimg" \
    FF_CFLAGS="" \
    FF_CXXFLAGS="" \
    FF_LDFLAGS="-pthread" \
    FF_LDEXEFLAGS="" \
    FF_LIBS="-lgomp"
