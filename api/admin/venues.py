"""
Управление площадками - админ API
"""
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from database import get_db, User, Venue
from logger import api_logger, log_exception
from api.schemas import (
    VenueResponse,
    VenueCreateRequest,
    VenueUpdateRequest,
    ErrorResponse
)
from .auth import verify_admin

router = APIRouter(prefix="/venues", tags=["admin-venues"])


@router.post("", response_model=VenueResponse, status_code=status.HTTP_201_CREATED)
async def create_venue(
    venue_data: VenueCreateRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Создать новую площадку"""
    api_logger.info(f"Admin {admin.id} creating venue: {venue_data.name}")
    
    try:
        venue = Venue(
            name=venue_data.name,
            address=venue_data.address,
            surface_type=venue_data.surface_type,
            capacity=venue_data.capacity,
            has_showers=venue_data.has_showers,
            has_drinking_water=venue_data.has_drinking_water,
            has_parking=venue_data.has_parking,
            contact_phone=venue_data.contact_phone,
            notes=venue_data.notes,
            image_url=venue_data.image_url
        )
        
        db.add(venue)
        await db.commit()
        await db.refresh(venue)
        
        api_logger.info(f"Venue created successfully: {venue.name} (ID: {venue.id})")
        
        return VenueResponse.from_orm(venue)
        
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error creating venue", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create venue: {str(e)}"
        )


@router.get("", response_model=List[VenueResponse])
async def get_all_venues(
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить все площадки (включая неактивные для админов)"""
    try:
        stmt = select(Venue).order_by(Venue.name)
        
        if not include_inactive:
            stmt = stmt.where(Venue.is_active == True)
        
        result = await db.execute(stmt)
        venues = result.scalars().all()
        
        api_logger.info(f"Retrieved {len(venues)} venues (include_inactive: {include_inactive})")
        
        return [VenueResponse.from_orm(venue) for venue in venues]
        
    except Exception as e:
        log_exception(api_logger, "Error fetching venues", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch venues: {str(e)}"
        )


@router.get("/{venue_id}", response_model=VenueResponse)
async def get_venue(
    venue_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Получить информацию о конкретной площадке"""
    try:
        stmt = select(Venue).where(Venue.id == venue_id)
        result = await db.execute(stmt)
        venue = result.scalar_one_or_none()
        
        if not venue:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Venue not found"
            )
        
        return VenueResponse.from_orm(venue)
        
    except HTTPException:
        raise
    except Exception as e:
        log_exception(api_logger, f"Error fetching venue {venue_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch venue: {str(e)}"
        )


@router.put("/{venue_id}", response_model=VenueResponse)
async def update_venue(
    venue_id: int,
    venue_data: VenueUpdateRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Обновить информацию о площадке"""
    api_logger.info(f"Admin {admin.id} updating venue {venue_id}")
    
    try:
        stmt = select(Venue).where(Venue.id == venue_id)
        result = await db.execute(stmt)
        venue = result.scalar_one_or_none()
        
        if not venue:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Venue not found"
            )
        
        # Обновляем только переданные поля
        update_data = venue_data.dict(exclude_unset=True)
        for field, value in update_data.items():
            setattr(venue, field, value)
        
        await db.commit()
        await db.refresh(venue)
        
        api_logger.info(f"Venue {venue_id} updated successfully")
        
        return VenueResponse.from_orm(venue)
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error updating venue {venue_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update venue: {str(e)}"
        )


@router.post("/{venue_id}/toggle-active")
async def toggle_venue_active(
    venue_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Переключить активность площадки"""
    api_logger.info(f"Admin {admin.id} toggling active status for venue {venue_id}")
    
    try:
        stmt = select(Venue).where(Venue.id == venue_id)
        result = await db.execute(stmt)
        venue = result.scalar_one_or_none()
        
        if not venue:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Venue not found"
            )
        
        # Переключаем активность
        venue.is_active = not venue.is_active
        
        await db.commit()
        
        api_logger.info(f"Venue {venue_id} active status changed to {venue.is_active}")
        
        return {
            "message": f"Venue active status updated to {venue.is_active}",
            "venue_id": venue_id,
            "is_active": venue.is_active
        }
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error toggling venue active status for venue {venue_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to toggle venue active status: {str(e)}"
        )


@router.delete("/{venue_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_venue(
    venue_id: int,
    force: bool = False,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Удалить площадку (только если нет связанных матчей или force=True)"""
    api_logger.info(f"Admin {admin.id} deleting venue {venue_id} (force: {force})")
    
    try:
        stmt = select(Venue).where(Venue.id == venue_id)
        result = await db.execute(stmt)
        venue = result.scalar_one_or_none()
        
        if not venue:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Venue not found"
            )
        
        # Проверяем связанные матчи если не force
        if not force:
            from database import Match
            from sqlalchemy import func
            
            match_stmt = select(func.count(Match.id)).where(Match.venue_id == venue_id)
            match_result = await db.execute(match_stmt)
            match_count = match_result.scalar()
            
            if match_count > 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Cannot delete venue with {match_count} associated matches. Use force=true to override."
                )
        
        # Удаляем площадку
        await db.delete(venue)
        await db.commit()
        
        api_logger.info(f"Venue {venue_id} deleted successfully")
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error deleting venue {venue_id}", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete venue: {str(e)}"
        )