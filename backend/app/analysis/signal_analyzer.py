"""Recognise database connections and machine-learning operations.

A match requires import evidence. A method called ``fit`` in a file that
imports no ML library is not reported.
"""

from app.analysis.models import Confidence

Match = tuple[str, str, Confidence, str]  # kind, target, confidence, basis

_DATABASE_CALLS = frozenset(
    {
        # Python
        "sqlite3.connect", "aiosqlite.connect", "psycopg2.connect",
        "psycopg.connect", "asyncpg.connect", "asyncpg.create_pool",
        "pymysql.connect", "mysql.connector.connect", "pymongo.MongoClient",
        "motor.motor_asyncio.AsyncIOMotorClient", "redis.Redis", "redis.from_url",
        "sqlalchemy.create_engine", "sqlalchemy.ext.asyncio.create_async_engine",
        "sqlmodel.create_engine",
        # JavaScript / TypeScript
        "@prisma/client.PrismaClient", "mongoose.connect",
        "mongoose.createConnection", "pg.Pool", "pg.Client",
        "mysql.createConnection", "mysql.createPool", "mysql2.createConnection",
        "mysql2.createPool", "mysql2/promise.createConnection",
        "mysql2/promise.createPool", "mongodb.MongoClient",
        "mongodb.MongoClient.connect", "sequelize.Sequelize", "sequelize",
        "redis.createClient", "ioredis", "knex",
        # Java
        "java.sql.DriverManager.getConnection",
        "com.mongodb.client.MongoClients.create",
    }
)

_LOAD_CALLS = frozenset(
    {
        "torch.load", "torch.jit.load", "torch.hub.load", "joblib.load",
        "tensorflow.keras.models.load_model", "keras.models.load_model",
        "keras.saving.load_model", "tensorflow.saved_model.load",
        "transformers.pipeline", "sentence_transformers.SentenceTransformer",
        "sentence_transformers.CrossEncoder", "onnxruntime.InferenceSession",
        "@tensorflow/tfjs.loadLayersModel", "@tensorflow/tfjs.loadGraphModel",
        "@tensorflow/tfjs-node.loadLayersModel",
        "onnxruntime-node.InferenceSession.create",
        "onnxruntime-web.InferenceSession.create",
    }
)
_PRETRAINED_PACKAGES = ("transformers.", "sentence_transformers.", "diffusers.")
_ML_PACKAGES = ("sklearn", "tensorflow", "keras", "xgboost", "lightgbm", "catboost")


def match_call(qualified: str | None) -> Match | None:
    """Match a call whose full imported name is known."""
    if qualified is None:
        return None
    basis = f"call resolves to imported '{qualified}'"
    if qualified in _DATABASE_CALLS:
        return "database", qualified, "high", basis
    if qualified in _LOAD_CALLS or (
        qualified.endswith(".from_pretrained")
        and qualified.startswith(_PRETRAINED_PACKAGES)
    ):
        return "model_load", qualified, "high", basis
    return None


def match_python_method(callee: str, origin: str) -> Match | None:
    """Match a method on an object whose origin is visible in this file.

    ``origin`` is the imported call that created the object. Without it nothing
    is reported: ``layout.fit()`` says nothing about machine learning.
    """
    receiver, _, method = callee.rpartition(".")
    if not receiver or not origin:
        return None
    from_ml = origin.startswith(tuple(p + "." for p in _ML_PACKAGES))
    loaded = origin in _LOAD_CALLS
    kind = None
    if method in ("fit", "fit_transform", "partial_fit") and from_ml:
        kind = "model_train"
    elif method in ("predict", "predict_proba") and (from_ml or loaded):
        kind = "model_inference"
    elif method == "train" and origin.startswith("transformers.") and "Trainer" in origin:
        kind = "model_train"
    elif method == "encode" and origin.startswith("sentence_transformers."):
        kind = "model_inference"
    elif method == "generate" and origin.startswith(_PRETRAINED_PACKAGES):
        kind = "model_inference"
    elif method == "run" and origin.startswith("onnxruntime."):
        kind = "model_inference"
    if kind is None:
        return None
    basis = f"method '{method}' on an object created by '{origin}'"
    return kind, callee, "medium", basis
