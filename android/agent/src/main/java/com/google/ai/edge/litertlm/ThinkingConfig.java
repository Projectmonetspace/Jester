package com.google.ai.edge.litertlm;

/** Whether the model thinks before it answers. The native library calls the getters. */
public final class ThinkingConfig {
    private final boolean enableThinking;
    private final int thinkingTokenBudget;

    public ThinkingConfig(boolean enableThinking, int thinkingTokenBudget) {
        this.enableThinking = enableThinking; this.thinkingTokenBudget = thinkingTokenBudget;
    }

    public boolean getEnableThinking() { return enableThinking; }
    public int getThinkingTokenBudget() { return thinkingTokenBudget; }
}
