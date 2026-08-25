import dlib
import numpy as np
import face_recognition_models
from sklearn.svm import SVC
import streamlit as st

from src.database.db import get_all_students


@st.cache_resource  
def load_dlib_models():
    detector = dlib.get_frontal_face_detector()

    sp = dlib.shape_predictor(
        face_recognition_models.pose_predictor_model_location()
    )

    facerec = dlib.face_recognition_model_v1(
        face_recognition_models.face_recognition_model_location()
    )

    return detector, sp, facerec


def get_face_embeddings(image_np):
    try:
        # Safety check: dlib expects 3-channel (RGB) images or grayscale.
        # If image has 4 channels (RGBA), slice it to 3 channels.
        if len(image_np.shape) == 3 and image_np.shape[2] == 4:
            image_np = image_np[:, :, :3]
        elif len(image_np.shape) == 2:
            # Grayscale to RGB
            image_np = np.stack((image_np,)*3, axis=-1)

        # Performance optimization: Resize very large images to max dimension of 1600
        max_dim = 1600
        h, w = image_np.shape[:2]
        if max(h, w) > max_dim:
            scale = max_dim / max(h, w)
            new_w = int(w * scale)
            new_h = int(h * scale)
            from PIL import Image
            img = Image.fromarray(image_np)
            img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            image_np = np.array(img)

        detector, sp, facerec = load_dlib_models()
        faces = detector(image_np, 1)

        encodings = []
        for face in faces:
            shape = sp(image_np, face)
            face_descriptor = facerec.compute_face_descriptor(image_np, shape, 1)
            encodings.append(np.array(face_descriptor))
        return encodings
    except Exception as e:
        st.error(f"Error in face embedding extraction: {e}")
        return []


@st.cache_resource
def get_trained_model():
    X = []
    y = []

    student_db = get_all_students()

    if not student_db:
        return None

    for student in student_db:
        embedding = student.get('face_embedding')
        if embedding:
            X.append(np.array(embedding))
            y.append(student.get('student_id'))

    if len(X) == 0:
        return None

    # We need at least 2 distinct classes to fit an SVC classifier.
    # Otherwise, fitting will throw a ValueError.
    unique_classes = set(y)
    if len(unique_classes) < 2:
        return {"clf": None, "X": X, "y": y}

    clf = SVC(kernel="linear", probability=True, class_weight="balanced")

    try:
        clf.fit(X, y)
    except Exception:
        clf = None

    return {"clf": clf, "X": X, "y": y}


def train_classifier():
    # Optimization: Clear only the get_trained_model cache instead of the entire Streamlit cache.
    # This prevents reloading heavy dlib and VoiceEncoder models from disk.
    get_trained_model.clear()
    model_data = get_trained_model()
    return bool(model_data)

def predict_attendance(class_image_np):
    encodings = get_face_embeddings(class_image_np)

    detected_student = {}

    model_data = get_trained_model()

    if not model_data:
        return detected_student, [], len(encodings)

    clf = model_data.get("clf")
    X_train = model_data["X"]
    y_train = model_data["y"]

    all_students = sorted(list(set(y_train)))

    for encoding in encodings:
        predicted_id = None
        confidence = 0.0
        used_fallback = False

        if clf is not None and len(all_students) >= 2:
            try:
                predicted_id = int(clf.predict([encoding])[0])
                probabilities = clf.predict_proba([encoding])[0]
                confidence = np.max(probabilities)
            except Exception:
                used_fallback = True
        else:
            used_fallback = True

        if used_fallback:
            # Distance-based matching fallback (nearest neighbor matching using L2 distance)
            best_dist = float('inf')
            for idx, student_id in enumerate(y_train):
                dist = np.linalg.norm(X_train[idx] - encoding)
                if dist < best_dist:
                    best_dist = dist
                    predicted_id = student_id
            
            # Estimate confidence based on L2 distance.
            # Dlib distance threshold is 0.6. If distance <= 0.6, confidence is high.
            confidence = 1.0 if (best_dist <= 0.6) else 0.5

        if predicted_id is not None and predicted_id in y_train:
            # Find the corresponding embedding for the predicted student to check resemblance
            student_embedding = X_train[y_train.index(predicted_id)]
            best_match_score = np.linalg.norm(student_embedding - encoding)
        else:
            continue

        resemblance_threshold = 0.55
        min_confidence = 0.60

        if best_match_score <= resemblance_threshold and confidence >= min_confidence:
            detected_student[predicted_id] = True
        elif best_match_score <= 0.50 and len(all_students) >= 2:
            # Verify it's clearly the best match
            distances = []
            for student_id in all_students:
                if student_id in y_train:
                    student_emb = X_train[y_train.index(student_id)]
                    dist = np.linalg.norm(student_emb - encoding)
                    distances.append((student_id, dist))
            
            if distances:
                distances.sort(key=lambda x: x[1])
                if distances[0][0] == predicted_id:
                    detected_student[predicted_id] = True

    return detected_student, all_students, len(encodings)
