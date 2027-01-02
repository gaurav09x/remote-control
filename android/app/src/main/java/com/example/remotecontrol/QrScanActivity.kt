package com.example.remotecontrol

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.os.Handler
import android.os.HandlerThread
import android.util.Size
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.TextView

/**
 * Camera scanner for the host QR pairing code. Uses the platform Camera2 API
 * and the pure-Kotlin QrDecoder; no third-party libraries. On success it
 * returns the decoded text in the "payload" intent extra.
 */
class QrScanActivity : Activity(), SurfaceHolder.Callback {
    private lateinit var previewView: SurfaceView
    private lateinit var statusText: TextView
    private lateinit var openSettingsButton: Button
    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var imageReader: ImageReader? = null
    private var backgroundThread: HandlerThread? = null
    private var backgroundHandler: Handler? = null
    private var surfaceReady = false
    private var started = false
    private var frameSize = Size(1280, 720)
    private var torchAvailable = false
    private var torchOn = false
    private var previewRequest: CaptureRequest.Builder? = null
    private lateinit var torchButton: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // The QR code holds the pairing secret. Block screenshots and the
        // recents preview in release builds, like the main screen.
        if ((applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) == 0) {
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
        setContentView(R.layout.activity_qr_scan)
        // #175: edge-to-edge; the top and bottom bars stay clear of the system bars.
        EdgeToEdge.enable(window)
        val qrRoot = findViewById<View>(R.id.qrPreview)
        EdgeToEdge.padForSystemBars(qrRoot, findViewById(R.id.qrTopBar), EDGE_TOP or EDGE_LEFT or EDGE_RIGHT)
        EdgeToEdge.padForSystemBars(qrRoot, findViewById(R.id.qrBottomBar), EDGE_BOTTOM or EDGE_LEFT or EDGE_RIGHT)
        previewView = findViewById(R.id.qrPreview)
        statusText = findViewById(R.id.qrStatus)
        torchButton = findViewById(R.id.qrTorch)
        torchButton.isEnabled = false
        torchButton.setOnClickListener { toggleTorch() }
        findViewById<View>(R.id.qrBack).setOnClickListener { finish() }
        openSettingsButton = findViewById(R.id.qrOpenSettings)
        openSettingsButton.setOnClickListener { openAppSettings() }
        findViewById<Button>(R.id.qrCancel).setOnClickListener { finish() }
        setStatus(QrStatus.HINT, getString(R.string.qr_scan_hint))
        previewView.holder.addCallback(this)
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.CAMERA), 21)
        }
    }

    /** Show a status message on the top bar. Problem messages use the danger color. */
    private fun setStatus(status: QrStatus, message: String) {
        statusText.text = message
        statusText.setTextColor(getColor(
            if (QrUi.isProblem(status)) R.color.rc_danger else R.color.rc_dim
        ))
    }

    private fun showPermissionDenied() {
        setStatus(QrStatus.PERMISSION_DENIED, getString(R.string.qr_permission_needed))
        openSettingsButton.visibility = View.VISIBLE
    }

    private fun openAppSettings() {
        val intent = Intent(
            Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
            Uri.fromParts("package", packageName, null),
        )
        startActivity(intent)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 21) {
            if (grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                openSettingsButton.visibility = View.GONE
                maybeStartCamera()
            } else {
                showPermissionDenied()
            }
        }
    }

    override fun onResume() {
        super.onResume()
        startBackground()
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            if (openSettingsButton.visibility == View.VISIBLE) showPermissionDenied()
            return
        }
        openSettingsButton.visibility = View.GONE
        if (statusText.text == getString(R.string.qr_permission_needed)) {
            setStatus(QrStatus.HINT, getString(R.string.qr_scan_hint))
        }
        maybeStartCamera()
    }

    override fun onPause() {
        super.onPause()
        turnTorchOff()
        stopCamera()
        stopBackground()
    }

    private fun startBackground() {
        if (backgroundThread != null) return
        val t = HandlerThread("rc-qr").also { it.start() }
        backgroundThread = t
        backgroundHandler = Handler(t.looper)
    }

    private fun stopBackground() {
        backgroundThread?.quitSafely()
        try {
            backgroundThread?.join(500)
        } catch (_: InterruptedException) {
        }
        backgroundThread = null
        backgroundHandler = null
    }

    override fun surfaceCreated(holder: SurfaceHolder) {
        surfaceReady = true
        maybeStartCamera()
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {}

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        surfaceReady = false
    }

    private fun maybeStartCamera() {
        if (started || !surfaceReady) return
        if (!::previewView.isInitialized) return
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return
        if (previewView.holder.surface?.isValid != true) return
        started = true
        startBackground()
        try {
            openCamera()
        } catch (e: Exception) {
            started = false
            setStatus(QrStatus.CAMERA_FAILED, getString(R.string.qr_camera_open_failed, e.message.orEmpty()))
        }
    }

    private fun openCamera() {
        val manager = getSystemService(Context.CAMERA_SERVICE) as CameraManager
        var cameraId: String? = null
        var flash = false
        for (id in manager.cameraIdList) {
            val ch = manager.getCameraCharacteristics(id)
            if (ch.get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK) {
                cameraId = id
                flash = ch.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
                val map = ch.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
                val sizes = map?.getOutputSizes(ImageFormat.YUV_420_888)
                frameSize = chooseSize(sizes) ?: Size(1280, 720)
                break
            }
        }
        if (cameraId == null) {
            setStatus(QrStatus.NO_CAMERA, getString(R.string.qr_no_back_camera))
            return
        }
        torchAvailable = flash
        if (!torchAvailable) torchButton.text = getString(R.string.qr_no_flash)
        val id = cameraId
        val reader = ImageReader.newInstance(
            frameSize.width, frameSize.height, ImageFormat.YUV_420_888, 2,
        )
        imageReader = reader
        // The listener runs on one HandlerThread, so frames are handled one
        // at a time and need no compare-and-set guard.
        reader.setOnImageAvailableListener({ r ->
            val image = r.acquireLatestImage() ?: return@setOnImageAvailableListener
            try {
                val luma = lumaFrom(image)
                val text = QrDecoder.decodeLuma(luma, image.width, image.height)
                if (text != null) {
                    val pairing = parseQrPairing(text)
                    if (pairing != null) {
                        runOnUiThread { finishWith(pairing) }
                    } else {
                        runOnUiThread {
                            if (!isFinishing) setStatus(QrStatus.NOT_PAIRING, getString(R.string.qr_not_pairing))
                        }
                    }
                }
            } finally {
                image.close()
            }
        }, backgroundHandler)
        manager.openCamera(id, object : CameraDevice.StateCallback() {
            override fun onOpened(camera: CameraDevice) {
                cameraDevice = camera
                try {
                    createSession(camera)
                } catch (e: Exception) {
                    runOnUiThread { setStatus(QrStatus.CAMERA_FAILED, getString(R.string.qr_session_failed, e.message.orEmpty())) }
                }
            }

            override fun onDisconnected(camera: CameraDevice) {
                camera.close()
                cameraDevice = null
            }

            override fun onError(camera: CameraDevice, error: Int) {
                camera.close()
                cameraDevice = null
                runOnUiThread { setStatus(QrStatus.CAMERA_FAILED, getString(R.string.qr_camera_error, error)) }
            }
        }, backgroundHandler)
    }

    private fun chooseSize(sizes: Array<out Size>?): Size? {
        if (sizes == null) return null
        val usable = sizes.filter { it.width <= 1280 && it.height <= 720 && it.width >= 320 }
        return (usable.maxByOrNull { it.width * it.height } ?: sizes.minByOrNull { it.width * it.height })
    }

    private fun createSession(camera: CameraDevice) {
        val reader = imageReader ?: return
        val previewSurface = previewView.holder.surface
        val targets = listOf<Surface>(previewSurface, reader.surface)
        @Suppress("DEPRECATION")
        camera.createCaptureSession(targets, object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(session: CameraCaptureSession) {
                captureSession = session
                try {
                    val request = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW)
                    request.addTarget(previewSurface)
                    request.addTarget(reader.surface)
                    request.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                    request.set(CaptureRequest.FLASH_MODE, CaptureRequest.FLASH_MODE_OFF)
                    previewRequest = request
                    session.setRepeatingRequest(request.build(), null, backgroundHandler)
                    runOnUiThread { if (torchAvailable) torchButton.isEnabled = true }
                } catch (e: Exception) {
                    runOnUiThread { setStatus(QrStatus.PREVIEW_FAILED, getString(R.string.qr_preview_failed, e.message.orEmpty())) }
                }
            }

            override fun onConfigureFailed(session: CameraCaptureSession) {
                runOnUiThread { setStatus(QrStatus.PREVIEW_FAILED, getString(R.string.qr_preview_start_failed)) }
            }
        }, backgroundHandler)
    }

    /** Copy the Y (luminance) plane into a compact byte array. */
    private fun lumaFrom(image: android.media.Image): ByteArray {
        val w = image.width
        val h = image.height
        val plane = image.planes[0]
        val buffer = plane.buffer
        val rowStride = plane.rowStride
        val pixelStride = plane.pixelStride
        val out = ByteArray(w * h)
        if (pixelStride == 1) {
            for (row in 0 until h) {
                val base = row * rowStride
                if (base + w <= buffer.limit()) {
                    buffer.position(base)
                    buffer.get(out, row * w, w)
                }
            }
        } else {
            for (row in 0 until h) {
                val base = row * rowStride
                for (col in 0 until w) {
                    val idx = base + col * pixelStride
                    if (idx < buffer.limit()) out[row * w + col] = buffer.get(idx)
                }
            }
        }
        return out
    }

    private fun finishWith(pairing: QrPairing) {
        if (isFinishing) return
        turnTorchOff()
        setResult(RESULT_OK, Intent()
            .putExtra("code", pairing.code)
            .putExtra("host_id", pairing.hostId)
            .putExtra("host", pairing.host)
            .putExtra("port", pairing.port)
            .putExtra("helper_port", pairing.helperPort)
            .putExtra("mac", pairing.mac))
        finish()
    }

    private fun toggleTorch() {
        if (!torchAvailable) return
        val builder = previewRequest ?: return
        val session = captureSession ?: return
        val next = !torchOn
        try {
            builder.set(
                CaptureRequest.FLASH_MODE,
                if (next) CaptureRequest.FLASH_MODE_TORCH else CaptureRequest.FLASH_MODE_OFF,
            )
            session.setRepeatingRequest(builder.build(), null, backgroundHandler)
            torchOn = next
            torchButton.text = if (torchOn) getString(R.string.qr_torch_off) else getString(R.string.qr_torch_on)
        } catch (e: Exception) {
            torchOn = false
            torchButton.text = getString(R.string.qr_torch_on)
            setStatus(QrStatus.CAMERA_FAILED, getString(R.string.qr_torch_failed, e.message.orEmpty()))
        }
    }

    private fun turnTorchOff() {
        if (!torchOn) return
        torchOn = false
        if (::torchButton.isInitialized) torchButton.text = getString(R.string.qr_torch_on)
        val builder = previewRequest ?: return
        val session = captureSession ?: return
        try {
            builder.set(CaptureRequest.FLASH_MODE, CaptureRequest.FLASH_MODE_OFF)
            session.setRepeatingRequest(builder.build(), null, backgroundHandler)
        } catch (_: Exception) {
        }
    }

    private fun stopCamera() {
        try {
            captureSession?.close()
        } catch (_: Exception) {
        }
        captureSession = null
        try {
            cameraDevice?.close()
        } catch (_: Exception) {
        }
        cameraDevice = null
        try {
            imageReader?.close()
        } catch (_: Exception) {
        }
        imageReader = null
        previewRequest = null
        started = false
    }
}
