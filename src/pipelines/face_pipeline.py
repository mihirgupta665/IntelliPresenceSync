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
    detector, sp, facerec = load_dlib_models()
    faces = detector(image_np, 1) # 2

    encodings = []

    for face in faces:
        shape = sp(image_np, face)
        face_descriptor = facerec.compute_face_descriptor(image_np, shape, 1)

        encodings.append(np.array(face_descriptor))

    return encodings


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

    clf = SVC(kernel="linear", probability=True, class_weight="balanced")

    try:
        clf.fit(X, y)

    except ValueError:
        pass

    return {"clf":clf, "X":X, "y":y}


def train_classifier():
    st.cache_resource.clear()
    model_data =  get_trained_model()
    return bool(model_data)

def predict_attendance(class_image_np):
    encodings = get_face_embeddings(class_image_np)

    detected_student = {}

    model_data = get_trained_model()

    # returning matched studends i> predicted_ids of students matched , ii> list of total students of database (student_ids of database), iii> total no. of students in the image (total encodings)
    if not model_data:
        return detected_student, [], len(encodings)

    clf = model_data["clf"]
    X_train = model_data["X"]
    y_train = model_data["y"]

    # database students ids
    all_students = sorted(list(set(y_train)))

    # real time encodings
    for encoding in encodings:
        if len(all_students) >= 2:   
            predicted_id = int(clf.predict([encoding])[0])
            # Get confidence scores from classifier
            probabilities = clf.predict_proba([encoding])[0]
            confidence = np.max(probabilities)
        else: # len = 1 as len = 0 is handled in function get_trained_model
            predicted_id = int(all_students[0])
            confidence = 1.0

        # obtaining exact correct embedding for further validation
        student_embedding = X_train[y_train.index(predicted_id)]

        # numpy linalg has the capabilities to perform operations even on embeddings i.e. vectors also on lists or array converted to np.array()
        best_match_score = np.linalg.norm(student_embedding - encoding)

        # Balanced validation: prioritize accuracy for actual matches while filtering clear false positives
        resemblance_threshold = 0.55
        min_confidence = 0.60

        if best_match_score <= resemblance_threshold and confidence >= min_confidence:
            detected_student[predicted_id] = True
        elif best_match_score <= 0.50 and len(all_students) >= 2:
            # Very strong match (distance <= 0.50) should be accepted even with moderate confidence
            if len(all_students) >= 2:
                # Verify it's clearly the best match
                distances = []
                for student_id in all_students:
                    student_emb = X_train[y_train.index(student_id)]
                    dist = np.linalg.norm(student_emb - encoding)
                    distances.append((student_id, dist))
                
                distances.sort(key=lambda x: x[1])
                
                if distances[0][0] == predicted_id:
                    detected_student[predicted_id] = True
            else:
                detected_student[predicted_id] = True

    # returning matched studends i> dictionary predicted_ids of students matched , ii> list of all students ids of all students in database (student_ids of database), iii> total no. of students in the image (length of all encodings array)
    return detected_student, all_students, len(encodings)
