from datetime import datetime, timedelta
from typing import Dict, Any
from motor.motor_asyncio import AsyncIOMotorDatabase
from bson import ObjectId


async def compute_features(patient_id: str, db: AsyncIOMotorDatabase) -> Dict[str, Any]:
    """
    Compute patient features from MongoDB dose logs.
    
    Args:
        patient_id: Patient ID as string
        db: MongoDB database instance
        
    Returns:
        Dictionary with all computed features
    """
    try:
        # Convert patient_id to ObjectId for MongoDB query
        patient_object_id = ObjectId(patient_id)
    except:
        # Invalid ObjectId format - return default features
        return {
            "patientId": patient_id,
            "totalLogs7d": 0,
            "totalLogs30d": 0,
            "missRate7d": 0.0,
            "missRate30d": 0.0,
            "delayMean": 0.0,
            "streakCurrent": 0,
            "streakBrokenCount": 0,
            "timeOfDayRisk": 0.0,
            "dayOfWeekRisk": 0.0,
            "adherence7d": 100.0,
            "adherence30d": 100.0
        }
    
    now = datetime.utcnow()
    seven_days_ago = now - timedelta(days=7)
    thirty_days_ago = now - timedelta(days=30)
    
    # Query dose logs for this patient
    doselogs_collection = db["doselogs"]
    
    # Get all logs for the patient in the last 30 days
    logs_cursor = doselogs_collection.find({
        "patientId": {"$in": [patient_object_id, patient_id]},
        "scheduledTime": {"$gte": thirty_days_ago}
    }).sort("scheduledTime", -1)
    
    logs = await logs_cursor.to_list(length=None)
    
    if not logs:
        # No logs found - return default features
        return {
            "patientId": patient_id,
            "totalLogs7d": 0,
            "totalLogs30d": 0,
            "missRate7d": 0.0,
            "missRate30d": 0.0,
            "delayMean": 0.0,
            "streakCurrent": 0,
            "streakBrokenCount": 0,
            "timeOfDayRisk": 0.0,
            "dayOfWeekRisk": 0.0,
            "adherence7d": 100.0,
            "adherence30d": 100.0
        }
    
    # Separate logs by time period
    logs_7d = [log for log in logs if log["scheduledTime"] >= seven_days_ago]
    logs_30d = logs
    
    # Basic counts
    total_logs_7d = len(logs_7d)
    total_logs_30d = len(logs_30d)
    
    # Miss rates
    missed_7d = len([log for log in logs_7d if log["status"] == "missed"])
    missed_30d = len([log for log in logs_30d if log["status"] == "missed"])
    
    miss_rate_7d = missed_7d / total_logs_7d if total_logs_7d > 0 else 0.0
    miss_rate_30d = missed_30d / total_logs_30d if total_logs_30d > 0 else 0.0
    
    # Delay mean for taken/delayed logs
    taken_or_delayed_30d = [log for log in logs_30d if log["status"] in ["taken", "delayed"] and log.get("delayMinutes") is not None]
    delay_mean = sum(log["delayMinutes"] for log in taken_or_delayed_30d) / len(taken_or_delayed_30d) if taken_or_delayed_30d else 0.0
    
    # Current streak (consecutive taken/delayed from most recent)
    streak_current = 0
    for log in logs_30d:
        if log["status"] in ["taken", "delayed"]:
            streak_current += 1
        else:
            break
    
    # Streak broken count (missed after taken in last 30 days)
    streak_broken_count = 0
    for i in range(1, len(logs_30d)):
        if logs_30d[i]["status"] in ["taken", "delayed"] and logs_30d[i-1]["status"] == "missed":
            streak_broken_count += 1
    
    # Time of day risk (evening misses 18:00-23:59 UTC)
    missed_logs_30d = [log for log in logs_30d if log["status"] == "missed"]
    evening_misses = len([log for log in missed_logs_30d if 18 <= log["scheduledTime"].hour <= 23])
    time_of_day_risk = evening_misses / len(missed_logs_30d) if missed_logs_30d else 0.0
    
    # Day of week risk (weekend misses)
    weekend_misses = len([log for log in missed_logs_30d if log["scheduledTime"].weekday() >= 5])  # 5=Saturday, 6=Sunday
    day_of_week_risk = weekend_misses / len(missed_logs_30d) if missed_logs_30d else 0.0
    
    # Adherence rates
    taken_or_delayed_7d = len([log for log in logs_7d if log["status"] in ["taken", "delayed"]])
    taken_or_delayed_30d = len([log for log in logs_30d if log["status"] in ["taken", "delayed"]])
    
    adherence_7d = (taken_or_delayed_7d / total_logs_7d * 100) if total_logs_7d > 0 else 100.0
    adherence_30d = (taken_or_delayed_30d / total_logs_30d * 100) if total_logs_30d > 0 else 100.0
    
    return {
        "patientId": patient_id,
        "totalLogs7d": total_logs_7d,
        "totalLogs30d": total_logs_30d,
        "missRate7d": miss_rate_7d,
        "missRate30d": miss_rate_30d,
        "delayMean": delay_mean,
        "streakCurrent": streak_current,
        "streakBrokenCount": streak_broken_count,
        "timeOfDayRisk": time_of_day_risk,
        "dayOfWeekRisk": day_of_week_risk,
        "adherence7d": adherence_7d,
        "adherence30d": adherence_30d
    }
