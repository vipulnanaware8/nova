package expo.modules.novaphone

import android.content.res.AssetManager
import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.KeywordSpotter
import com.k2fsa.sherpa.onnx.KeywordSpotterConfig
import com.k2fsa.sherpa.onnx.OnlineModelConfig
import com.k2fsa.sherpa.onnx.OnlineStream
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig

/**
 * On-device "Hey Nova" spotting (sherpa-onnx, small zipformer KWS model in assets/kws).
 * Nothing leaves the phone until this fires.
 */
class WakeWord(assets: AssetManager) {
  private val spotter: KeywordSpotter
  private var stream: OnlineStream

  init {
    val config = KeywordSpotterConfig().apply {
      featConfig = FeatureConfig().apply {
        sampleRate = SAMPLE_RATE
        featureDim = 80
      }
      modelConfig = OnlineModelConfig().apply {
        transducer = OnlineTransducerModelConfig().apply {
          encoder = "kws/encoder.int8.onnx"
          decoder = "kws/decoder.onnx"
          joiner = "kws/joiner.int8.onnx"
        }
        tokens = "kws/tokens.txt"
        numThreads = 1
        provider = "cpu"
        modelType = "zipformer2"
      }
      keywordsFile = "kws/keywords.txt"
      keywordsThreshold = THRESHOLD
      keywordsScore = SCORE
      numTrailingBlanks = 1
      maxActivePaths = 4
    }
    spotter = KeywordSpotter(assets, config)
    stream = spotter.createStream("")
  }

  /** Feed 16 kHz mono samples (-1..1). Returns true when "Hey Nova" was just heard. */
  fun feed(samples: FloatArray): Boolean {
    stream.acceptWaveform(samples, SAMPLE_RATE)
    var heard = false
    while (spotter.isReady(stream)) {
      spotter.decode(stream)
      if (spotter.getResult(stream).keyword.isNotEmpty()) {
        heard = true
        spotter.reset(stream)
      }
    }
    return heard
  }

  /** Forget partial audio (after a pause or a handled request). */
  fun reset() {
    stream.release()
    stream = spotter.createStream("")
  }

  fun release() {
    stream.release()
    spotter.release()
  }

  companion object {
    const val SAMPLE_RATE = 16000
    // tuned on the PC with the same model (see docs/PROJECT_LOG.md); the PC double-checks every clip
    const val THRESHOLD = 0.2f
    const val SCORE = 1.5f
  }
}
