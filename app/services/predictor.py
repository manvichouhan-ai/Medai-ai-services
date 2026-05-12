import os
import logging
from datetime import datetime
from typing import Dict, Any, List
from motor.motor_asyncio import AsyncIOMotorDatabase
from bson import ObjectId
from .features import compute_features
from .classifier import predict

logger = logging.getLogger(__name__)

_groq_client = None
_redis_client = None
_redis_checked = False


def _get_groq_client():
    global _groq_client
    if _groq_client is None:
        try:
            from groq import Groq
            api_key = os.getenv("GROQ_API_KEY")
            if api_key:
                _groq_client = Groq(api_key=api_key)
        except Exception:
            pass
    return _groq_client


def _get_redis_client():
    global _redis_client, _redis_checked
    if _redis_checked:
        return _redis_client
    _redis_checked = True
    url = os.getenv("REDIS_URL")
    if not url:
        return None
    try:
        import redis
        client = redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        _redis_client = client
    except Exception:
        pass
    return _redis_client


async def _generate_groq_insight(patient_id: str, features: Dict[str, Any]) -> str:
    FALLBACK = "This patient's adherence data has been reviewed. Please consult their care plan for personalized guidance."
    cache_key = f"insight:{patient_id}"

    rc = _get_redis_client()

    if rc:
        try:
            cached = rc.get(cache_key)
            if cached:
                return cached.decode("utf-8")
        except Exception:
            pass

    try:
        client = _get_groq_client()
        if not client:
            return FALLBACK

        prompt = (
            f"You are a medical AI assistant. A patient has these medication adherence metrics: "
            f"miss rate this week: {features.get('missRate7d', 0):.0%}, "
            f"average delay when taken: {features.get('delayMean', 0):.0f} minutes, "
            f"current streak: {features.get('streakCurrent', 0)} days, "
            f"30-day adherence: {features.get('adherence30d', 0):.0%}. "
            f"Write 2 warm, encouraging sentences summarizing their adherence pattern, "
            f"then 1 specific actionable recommendation. Max 60 words. Be personal and supportive."
        )
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=120,
            temperature=0.7,
        )
        insight = response.choices[0].message.content.strip()

        if rc:
            try:
                rc.setex(cache_key, 21600, insight)
            except Exception:
                pass

        return insight
    except Exception as e:
        logger.warning(f"Groq insight generation failed: {e}")
        return FALLBACK


async def get_prediction(patient_id: str, db: AsyncIOMotorDatabase) -> Dict[str, Any]:
    """
    Get prediction for a specific patient.
    
    Args:
        patient_id: Patient ID as string
        db: MongoDB database instance
        
    Returns:
        Dictionary with prediction results
    """
    try:
        # Validate patient_id format
        ObjectId(patient_id)
    except:
        logger.warning(f"[predict] invalid ObjectId — returning default patient_id={patient_id}")
        return {
            "patientId": patient_id,
            "riskScore": 0.3,
            "riskLevel": "low",
            "topFactors": ["Invalid patient ID format"],
            "insightText": "Unable to process patient data due to invalid ID format.",
            "features": {},
            "modelType": "logistic_regression"
        }

    # Compute features
    features = await compute_features(patient_id, db)

    # Handle insufficient data
    if features["totalLogs30d"] < 3:
        return {
            "patientId": patient_id,
            "riskScore": 0.4,
            "riskLevel": "medium",
            "topFactors": ["Insufficient data for accurate prediction"],
            "insightText": "Not enough medication data available to make a reliable prediction.",
            "features": features,
            "modelType": "logistic_regression"
        }

    # Get prediction from classifier
    prediction = predict(features)
    insight_text = await _generate_groq_insight(patient_id, features)
    
    # Merge and return results
    return {
        "patientId": patient_id,
        "riskScore": prediction["riskScore"],
        "riskLevel": prediction["riskLevel"],
        "topFactors": prediction["topFactors"],
        "insightText": insight_text,
        "features": features,
        "modelType": prediction["modelType"]
    }


async def get_batch_predictions(db: AsyncIOMotorDatabase) -> Dict[str, Any]:
    """
    Get predictions for all patients with dose logs.
    
    Args:
        db: MongoDB database instance
        
    Returns:
        Dictionary with batch prediction results
    """
    # Get distinct patient IDs from doselogs collection
    doselogs_collection = db["doselogs"]
    pipeline = [
        {"$group": {"_id": "$patientId"}},
        {"$sort": {"_id": 1}}
    ]
    
    cursor = doselogs_collection.aggregate(pipeline)
    patient_docs = await cursor.to_list(length=None)
    
    # Extract patient IDs as strings
    patient_ids = [str(doc["_id"]) for doc in patient_docs]
    
    # Get predictions for each patient
    predictions = []
    high_risk_count = 0
    
    for patient_id in patient_ids:
        try:
            prediction = await get_prediction(patient_id, db)
            predictions.append(prediction)
            
            if prediction["riskLevel"] == "high":
                high_risk_count += 1
                
        except Exception as e:
            # Log error but continue with other patients
            print(f"Error processing patient {patient_id}: {str(e)}")
            continue
    
    return {
        "predictions": predictions,
        "total": len(predictions),
        "highRiskCount": high_risk_count,
        "processedAt": datetime.utcnow()
    }
