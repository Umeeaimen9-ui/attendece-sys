"""Face detection (YuNet) and recognition (SFace) helpers using OpenCV."""

import base64
import os
import threading
import urllib.request
import cv2
import numpy as np

MODELS_DIR = os.path.join(os.path.dirname(__file__), "models")
YUNET_PATH = os.path.join(MODELS_DIR, "face_detection_yunet_2023mar.onnx")
SFACE_PATH = os.path.join(MODELS_DIR, "face_recognition_sface_2021dec.onnx")

YUNET_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
SFACE_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx"

COSINE_THRESHOLD = 0.363

_model_lock = threading.Lock()
_detector = None
_recognizer = None


def _ensure_models():
    """Download OpenCV YuNet and SFace ONNX models once if missing."""
    os.makedirs(MODELS_DIR, exist_ok=True)
    if not os.path.exists(YUNET_PATH):
        urllib.request.urlretrieve(YUNET_URL, YUNET_PATH)
    if not os.path.exists(SFACE_PATH):
        urllib.request.urlretrieve(SFACE_URL, SFACE_PATH)


def _get_models():
    """Lazy-load and return (detector, recognizer)."""
    global _detector, _recognizer
    if _detector is None or _recognizer is None:
        _ensure_models()
        _detector = cv2.FaceDetectorYN.create(
            model=YUNET_PATH,
            config="",
            input_size=(320, 320),
            score_threshold=0.85,
            nms_threshold=0.3,
            top_k=5000,
        )
        _recognizer = cv2.FaceRecognizerSF.create(
            model=SFACE_PATH,
            config="",
        )
    return _detector, _recognizer


def decode_image_from_bytes(image_bytes: bytes):
    """Convert raw image bytes (JPG/PNG) into an OpenCV BGR numpy array."""
    np_arr = np.frombuffer(image_bytes, np.uint8)
    return cv2.imdecode(np_arr, cv2.IMREAD_COLOR)


def decode_base64_image(data_url: str):
    """Decode a base64 data URL (from browser webcam canvas) into a BGR image."""
    if "," in data_url:
        data_url = data_url.split(",", 1)[1]
    image_bytes = base64.b64decode(data_url)
    return decode_image_from_bytes(image_bytes)


def extract_single_face_encoding(bgr_image):
    """
    Detect faces in a BGR image and return (encoding_bytes, error_message).
    Requires exactly one face so registrations stay clean and accurate.
    """
    if bgr_image is None:
        return None, "Invalid or unreadable image."

    h, w = bgr_image.shape[:2]
    with _model_lock:
        detector, recognizer = _get_models()
        detector.setInputSize((w, h))
        _, faces = detector.detect(bgr_image)

        if faces is None or len(faces) == 0:
            return None, "No face detected. Please face the camera in good lighting."
        if len(faces) > 1:
            return None, "Multiple faces detected. Only one student should be in the frame."

        aligned = recognizer.alignCrop(bgr_image, faces[0])
        feature = recognizer.feature(aligned)

    encoding_bytes = feature.astype(np.float32).tobytes()
    return encoding_bytes, None


def match_face_in_frame(bgr_image, stored_records, threshold: float = COSINE_THRESHOLD):
    """
    Detect the primary face in a webcam frame and match it against stored records.
    Returns a dict with match details and bounding box.
    """
    if bgr_image is None:
        return {"found": False, "matched": False, "message": "Invalid camera frame."}

    h, w = bgr_image.shape[:2]
    with _model_lock:
        detector, recognizer = _get_models()
        detector.setInputSize((w, h))
        _, faces = detector.detect(bgr_image)

        if faces is None or len(faces) == 0:
            return {"found": False, "matched": False, "message": "Scanning for face..."}

        primary_face = max(faces, key=lambda f: f[2] * f[3])
        x, y, fw, fh = [int(v) for v in primary_face[:4]]
        box = {"top": y, "right": x + fw, "bottom": y + fh, "left": x}

        if not stored_records:
            return {"found": True, "matched": False, "box": box, "message": "No faces registered yet."}

        aligned = recognizer.alignCrop(bgr_image, primary_face)
        live_feature = recognizer.feature(aligned)

        best_score = -1.0
        best_student = None
        for rec in stored_records:
            known_feature = np.frombuffer(bytes(rec["encoding"]), dtype=np.float32).reshape(1, -1)
            score = float(recognizer.match(known_feature, live_feature, cv2.FaceRecognizerSF_FR_COSINE))
            if score > best_score:
                best_score = score
                best_student = rec

    if best_student is not None and best_score >= threshold:
        confidence = round(min(max(best_score, 0.0), 1.0) * 100, 1)
        return {
            "found": True,
            "matched": True,
            "box": box,
            "student_id": best_student["student_id"],
            "username": best_student["username"],
            "full_name": best_student["full_name"],
            "confidence": confidence,
        }

    return {
        "found": True,
        "matched": False,
        "box": box,
        "message": "Face not recognized.",
    }


def save_student_face_image(bgr_image, student_id: int, upload_folder: str) -> str:
    """Save reference face image to static/faces/ and return the relative path."""
    os.makedirs(upload_folder, exist_ok=True)
    filename = f"student_{student_id}.jpg"
    full_path = os.path.join(upload_folder, filename)
    cv2.imwrite(full_path, bgr_image)
    return f"faces/{filename}"