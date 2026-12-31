package com.google.ai.edge.litertlm;

/** How the next word is picked. The native library calls the getters. */
public final class SamplerConfig {
    private final int topK;
    private final double topP;
    private final double temperature;
    private final int seed;

    public SamplerConfig(int topK, double topP, double temperature, int seed) {
        this.topK = topK; this.topP = topP; this.temperature = temperature; this.seed = seed;
    }

    public int getTopK() { return topK; }
    public double getTopP() { return topP; }
    public double getTemperature() { return temperature; }
    public int getSeed() { return seed; }
}
