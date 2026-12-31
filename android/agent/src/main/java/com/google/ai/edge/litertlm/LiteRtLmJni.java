package com.google.ai.edge.litertlm;

/**
 * The native functions of Google's LiteRT-LM 0.21.0 (Apache-2.0) that Jester calls. The library itself is not in the app: it is an
 * optional download (PhoneModels.kt). It finds these methods by this class's name and their exact signatures, so nothing here may be
 * renamed or changed without a library of another version; proguard-rules.pro keeps the names.
 */
public final class LiteRtLmJni {
    private LiteRtLmJni() {}

    /** The library calls these from a thread of its own. */
    public interface JniMessageCallback {
        void onMessage(String messageJson);
        void onDone(String statsJson);
        void onError(int code, String message);
    }

    public static native long nativeCreateEngine(String model, String backend, String visionBackend, String audioBackend, int maxTokens,
        int maxImages, String cacheDir, boolean benchmark, Boolean speculative, String a, String b, String c, int threads, int audioThreads,
        int visionTokens, int activationType, Boolean d, Integer e, Float f, Boolean g, Boolean h, Boolean i, Boolean j, Boolean k);

    public static native void nativeDeleteEngine(long engine);

    public static native long nativeCreateConversation(long engine, SamplerConfig sampler, String messagesJson, String toolsJson,
        String channelsJson, String extraContextJson, boolean constrained, Boolean filter, String template, String lora, String alora,
        boolean prefill, int maxOutputTokens, ThinkingConfig thinking, boolean responseFormat, Boolean speculative, Integer mode, Float length);

    public static native void nativeDeleteConversation(long conversation);

    public static native void nativeSendMessageAsync(long conversation, String messageJson, String extraContextJson, JniMessageCallback callback,
        Integer visionTokens, RepetitionPenaltyConfig repetition, NoRepeatNgramConfig ngram, int[] suppressed, int maxOutputTokens,
        ThinkingConfig thinking, int constraintType, String constraint, int toolChoice, String[] toolNames);

    public static native void nativeConversationCancelProcess(long conversation);

    public static native int nativeConversationGetTokenCount(long conversation);

    public static native void nativeSetMinLogSeverity(int severity);
}
