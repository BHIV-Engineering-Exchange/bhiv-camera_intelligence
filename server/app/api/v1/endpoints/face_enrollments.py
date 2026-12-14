from typing import Annotated
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.user import User
from app.schemas.face_enrollment import (
    FaceEnrollmentCreate,
    FaceEnrollmentResponse,
    FaceEnrollmentDetailResponse,
    EdgeFaceTemplateSyncResponse,
)
from app.api.deps import (
    require_viewer,
    require_operator,
    require_location_admin,
)
from app.services import face_enrollment_service
from app.services.edge_bridge_service import edge_bridge_service

router = APIRouter(tags=["Face Enrollments"])


@router.post(
    "/employees/{employee_id}/face-enrollments",
    response_model=FaceEnrollmentDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Enroll face template for employee",
    description="Register a 512D AuraFace embedding template or sample. Enforces vector normalization and active template uniqueness.",
)
def enroll_face_template(
    employee_id: int,
    data: FaceEnrollmentCreate,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> FaceEnrollmentDetailResponse:
    embedding = face_enrollment_service.enroll_face_template(
        db=db,
        employee_id=employee_id,
        data=data,
        current_user=current_user,
    )
    return face_enrollment_service.format_enrollment_detail(db=db, embedding=embedding)


@router.post(
    "/employees/{employee_id}/face-enrollments/upload",
    response_model=FaceEnrollmentDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Enroll employee face template from one or more portrait images",
    description=(
        "Upload 1 to 5 consented portrait images (JPEG/PNG/WebP across frontal or side angles), extract genuine 512D AuraFace embeddings "
        "via the Edge AI Engine (RetinaFace + 112x112 alignment + AuraFace ONNX), L2-normalize or fuse multi-angle samples, "
        "persist to PostgreSQL, and trigger edge template synchronization."
    ),
)
async def enroll_face_from_image(
    employee_id: int,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile | None, File(description="Single reference portrait image")] = None,
    files: Annotated[list[UploadFile] | None, File(description="Up to 5 consented reference portrait images across angles")] = None,
    is_template: Annotated[bool, Form()] = True,
    sample_count: Annotated[int, Form(ge=1, le=50)] = 1,
    is_active: Annotated[bool, Form()] = True,
) -> FaceEnrollmentDetailResponse:
    import math

    uploads: list[UploadFile] = []
    if files:
        uploads.extend(files)
    if file is not None:
        uploads.append(file)
    if not uploads:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one portrait image file must be provided.",
        )
    if len(uploads) > 5:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum 5 portrait images allowed per enrollment submission.",
        )

    extracted_vectors: list[list[float]] = []
    quality_scores: list[float] = []
    filenames: list[str] = []
    model_name = "auraface_v1_glintr100"
    model_version = "v1"

    for upload in uploads:
        if upload.content_type and upload.content_type.lower() not in (
            "image/jpeg",
            "image/jpg",
            "image/png",
            "image/webp",
            "application/octet-stream",
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported image format. Please upload JPEG, PNG, or WebP.",
            )

        image_bytes = await upload.read()
        if not image_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Uploaded portrait image '{upload.filename or 'image'}' is empty.",
            )
        if len(image_bytes) > 5 * 1024 * 1024:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Portrait image '{upload.filename or 'image'}' exceeds maximum 5MB size limit.",
            )

        extracted = await edge_bridge_service.extract_face_embedding(
            image_bytes=image_bytes,
            filename=upload.filename or "portrait.jpg",
            content_type=upload.content_type or "image/jpeg",
        )
        extracted_vectors.append([float(v) for v in extracted["embedding"]])
        if extracted.get("quality_score") is not None:
            quality_scores.append(float(extracted["quality_score"]))
        if upload.filename:
            filenames.append(upload.filename)
        model_name = extracted.get("model_name", model_name)
        model_version = extracted.get("model_version", model_version)

    if len(extracted_vectors) == 1:
        fused_embedding = extracted_vectors[0]
    else:
        summed = [sum(vec[i] for vec in extracted_vectors) for i in range(512)]
        norm = math.sqrt(sum(v * v for v in summed))
        if norm <= 1e-6:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Multi-angle face embeddings collapsed during normalization.",
            )
        fused_embedding = [v / norm for v in summed]

    avg_quality = (
        round(sum(quality_scores) / len(quality_scores), 4)
        if quality_scores
        else None
    )
    source_ref = ", ".join(filenames)[:250] if filenames else None

    data = FaceEnrollmentCreate(
        embedding=fused_embedding,
        model_name=model_name,
        model_version=model_version,
        is_template=is_template,
        sample_count=max(sample_count, len(extracted_vectors)),
        quality_score=avg_quality,
        source_image_ref=source_ref,
        is_active=is_active,
    )
    embedding = face_enrollment_service.enroll_face_template(
        db=db,
        employee_id=employee_id,
        data=data,
        current_user=current_user,
    )
    await edge_bridge_service.trigger_sync()
    return face_enrollment_service.format_enrollment_detail(db=db, embedding=embedding)


@router.get(
    "/employees/{employee_id}/face-enrollments",
    response_model=list[FaceEnrollmentResponse],
    summary="List face enrollment metadata for employee",
    description="Retrieve face enrollment metadata. Never exposes raw embedding vectors or biometric coordinates.",
)
def list_employee_face_enrollments(
    employee_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
    is_template: Annotated[bool | None, Query(description="Filter by primary template flag")] = None,
    is_active: Annotated[bool | None, Query(description="Filter by active status")] = None,
    model_name: Annotated[str | None, Query(description="Filter by AI model architecture")] = None,
) -> list[FaceEnrollmentResponse]:
    embeddings = face_enrollment_service.list_employee_face_enrollments(
        db=db,
        employee_id=employee_id,
        user=current_user,
        is_template=is_template,
        is_active=is_active,
        model_name=model_name,
    )
    return [face_enrollment_service.format_enrollment_response(e) for e in embeddings]


@router.get(
    "/face-enrollments/edge-sync",
    response_model=EdgeFaceTemplateSyncResponse,
    summary="Synchronize active employee face templates to Edge AI",
    description="Narrowly scoped edge synchronization endpoint returning active primary templates for enrolled active employees. Requires operator or higher privileges.",
)
def sync_face_templates_for_edge(
    current_user: Annotated[User, Depends(require_operator)],
    db: Annotated[Session, Depends(get_db)],
    location_id: Annotated[int | None, Query(description="Optional location filter")] = None,
    model_name: Annotated[
        str | None,
        Query(description="Filter by biometric model name (default: auraface_v1_glintr100)"),
    ] = "auraface_v1_glintr100",
    model_version: Annotated[
        str | None, Query(description="Optional model version filter")
    ] = None,
) -> EdgeFaceTemplateSyncResponse:
    return face_enrollment_service.list_active_templates_for_edge_sync(
        db=db,
        user=current_user,
        location_id=location_id,
        model_name=model_name,
        model_version=model_version,
    )


@router.get(
    "/face-enrollments/{embedding_id}",
    response_model=FaceEnrollmentDetailResponse,
    summary="Get face enrollment details",
    description="Retrieve face template metadata and employee association details without embedding vectors.",
)
def get_face_enrollment(
    embedding_id: int,
    current_user: Annotated[User, Depends(require_viewer)],
    db: Annotated[Session, Depends(get_db)],
) -> FaceEnrollmentDetailResponse:
    embedding = face_enrollment_service.get_face_enrollment_by_id(
        db=db, embedding_id=embedding_id, user=current_user
    )
    return face_enrollment_service.format_enrollment_detail(db=db, embedding=embedding)


@router.delete(
    "/face-enrollments/{embedding_id}",
    response_model=FaceEnrollmentResponse,
    summary="Deactivate face template",
    description="Soft-deactivate a face template (sets is_active=False, is_template=False).",
)
def deactivate_face_enrollment(
    embedding_id: int,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> FaceEnrollmentResponse:
    embedding = face_enrollment_service.deactivate_face_enrollment(
        db=db, embedding_id=embedding_id, current_user=current_user
    )
    return face_enrollment_service.format_enrollment_response(embedding)


@router.post(
    "/face-enrollments/{embedding_id}/set-primary",
    response_model=FaceEnrollmentDetailResponse,
    summary="Set primary active face template",
    description="Designate an existing template as the active primary recognition template for the employee.",
)
def set_primary_face_template(
    embedding_id: int,
    current_user: Annotated[User, Depends(require_location_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> FaceEnrollmentDetailResponse:
    embedding = face_enrollment_service.set_primary_face_template(
        db=db, embedding_id=embedding_id, current_user=current_user
    )
    return face_enrollment_service.format_enrollment_detail(db=db, embedding=embedding)
