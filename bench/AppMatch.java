import dev.jester.agent.Clauses;
import java.util.ArrayList;
import java.util.List;

/** Run with java -cp <agent.jar>:<kotlin-stdlib.jar> bench/AppMatch.java before (or after). */
class AppMatch {
    static final String command = "open chrome and search about transformers";
    static final double[] times = {0, .12, .25, .5};

    public static void main(String[] args) {
        for (int size : new int[] {100, 500, 1000}) {
            List<String> names = new ArrayList<>();
            for (int i = 0; i < size-1; i++) names.add("Desktop Utility " + i);
            names.add("Google Chrome");
            for (int round = 0; round < 31; round++) {
                long start = System.nanoTime();
                var early = new Clauses.Early(names);
                int found = 0;
                for (double time : times) {
                    Integer match = early.feed("open chrome", command, time);
                    if (match != null) {
                        if (match != size-1 || time != .12) throw new AssertionError("unexpected match");
                        found++;
                    }
                }
                long elapsed = System.nanoTime()-start;
                if (found != 1) throw new AssertionError("unexpected match count");
                System.out.printf("%s,%d,%d,%d,%d%n", args[0], size, round, elapsed, found);
            }
        }
    }
}
