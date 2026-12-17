package ca.simplesecurity.pixelsleep.record

import kotlin.math.abs
import kotlin.math.sqrt

/**
 * Works out which slots of the raw PPG frame carry red, infrared and green.
 *
 * Google does not document the slot order, and not every slot is driven. The
 * probe collects a short window, then scores each slot on how much of a pulse
 * it carries. Green returns the strongest pulse at the wrist, so the slot with
 * the best perfusion index is taken as green. Among the remaining active slots
 * the ordering red, infrared, green by DC level is used, which matches what the
 * Spo2Helper project found on Pixel Watch hardware.
 *
 * The result is a starting point, not a certainty. The diagnostics screen shows
 * the scores so the assignment can be overridden by hand.
 */
class ChannelProbe(private val channelCount: Int, private val sampleRateHz: Double) {

    private val series = Array(channelCount) { ArrayList<Float>(4096) }

    fun add(values: FloatArray, n: Int) {
        for (i in 0 until minOf(n, channelCount)) series[i].add(values[i])
    }

    fun samples(): Int = if (channelCount == 0) 0 else series[0].size

    data class ChannelStats(
        val index: Int,
        val dc: Double,
        val ac: Double,
        val perfusionIndex: Double,
        val dominantHz: Double,
        val active: Boolean
    )

    fun analyse(): List<ChannelStats> = (0 until channelCount).map { i ->
        val x = series[i]
        if (x.size < 32) return@map ChannelStats(i, 0.0, 0.0, 0.0, 0.0, false)

        val dc = x.sumOf { it.toDouble() } / x.size
        // Band limit to the plausible pulse range before measuring AC, so slot
        // noise and baseline drift do not read as a pulse.
        val filtered = bandpass(x, 0.7, 4.0)
        val ac = sqrt(filtered.sumOf { it * it } / filtered.size)
        val pi = if (abs(dc) > 1e-6) ac / abs(dc) * 100.0 else 0.0
        val f = dominantFrequency(filtered)
        val active = abs(dc) > 1.0 && ac > 1e-9
        ChannelStats(i, dc, ac, pi, f, active)
    }

    /** Red, infrared, green. Any that cannot be determined comes back as -1. */
    fun assign(stats: List<ChannelStats>): Triple<Int, Int, Int> {
        val active = stats.filter { it.active }
        if (active.isEmpty()) return Triple(-1, -1, -1)

        // Green: strongest pulse with a plausible heart rate.
        val green = active
            .filter { it.dominantHz in 0.7..3.5 }
            .maxByOrNull { it.perfusionIndex }
            ?: active.maxByOrNull { it.perfusionIndex }

        val rest = active
            .filter { it.index != green?.index && it.dominantHz in 0.6..4.0 }
            .sortedBy { abs(it.dc) }

        val red = rest.getOrNull(0)
        val ir = rest.getOrNull(1)
        return Triple(red?.index ?: -1, ir?.index ?: -1, green?.index ?: -1)
    }

    private fun bandpass(x: List<Float>, lowHz: Double, highHz: Double): DoubleArray {
        val n = x.size
        val out = DoubleArray(n)
        // Two one-pole stages: a high pass to strip DC and drift, then a low
        // pass. Enough to measure pulse amplitude; the real filtering happens
        // off-device in the analysis pipeline.
        val dtHp = 1.0 / (2 * Math.PI * lowHz)
        val aHp = dtHp / (dtHp + 1.0 / sampleRateHz)
        val dtLp = 1.0 / (2 * Math.PI * highHz)
        val aLp = (1.0 / sampleRateHz) / (dtLp + 1.0 / sampleRateHz)

        var prevIn = x[0].toDouble()
        var hp = 0.0
        var lp = 0.0
        for (i in 0 until n) {
            val v = x[i].toDouble()
            hp = aHp * (hp + v - prevIn)
            prevIn = v
            lp += aLp * (hp - lp)
            out[i] = lp
        }
        return out
    }

    /** Coarse spectral peak by the Goertzel algorithm over the pulse band. */
    private fun dominantFrequency(x: DoubleArray): Double {
        if (x.size < 64) return 0.0
        var bestF = 0.0
        var bestP = -1.0
        var f = 0.6
        while (f <= 4.0) {
            val p = goertzel(x, f)
            if (p > bestP) {
                bestP = p
                bestF = f
            }
            f += 0.02
        }
        return bestF
    }

    private fun goertzel(x: DoubleArray, freqHz: Double): Double {
        val w = 2.0 * Math.PI * freqHz / sampleRateHz
        val coeff = 2.0 * Math.cos(w)
        var s1 = 0.0
        var s2 = 0.0
        for (v in x) {
            val s0 = v + coeff * s1 - s2
            s2 = s1
            s1 = s0
        }
        return s1 * s1 + s2 * s2 - coeff * s1 * s2
    }
}
