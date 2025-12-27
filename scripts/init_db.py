#!/usr/bin/env python3
"""
Database initialization script for production deployment
"""
import asyncio
import sys
import os

# Add app directory to Python path
sys.path.insert(0, '/app')

async def init_database():
    """Initialize database with tables and test data"""
    try:
        from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
        from sqlalchemy import select
        from config import config
        
        print("🔗 Connecting to database...")
        
        # Create engine
        engine = create_async_engine(
            config.database.async_url,
            echo=False,
            pool_size=5,
            max_overflow=10,
            pool_pre_ping=True
        )
        
        # Import models
        from database.models import Base, Venue
        print("📦 Models imported successfully")
        
        # Create all tables
        async with engine.begin() as conn:
            print("🏗️ Creating database tables...")
            await conn.run_sync(Base.metadata.create_all)
            print("✅ All tables created successfully!")
        
        # Create test data if needed
        async with AsyncSession(engine) as session:
            # Check if venues exist
            result = await session.execute(select(Venue))
            existing_venues = result.scalars().all()
            
            if not existing_venues:
                print("🏟️ Creating default venue...")
                
                default_venue = Venue(
                    name="Основная площадка",
                    address="ул. Спортивная, 1",
                    surface_type="artificial_grass",
                    capacity=20,
                    has_showers=True,
                    has_drinking_water=True,
                    has_parking=True,
                    contact_phone="+7 (999) 123-45-67",
                    notes="Основная площадка для игр"
                )
                
                session.add(default_venue)
                await session.commit()
                print("✅ Default venue created!")
            else:
                print(f"ℹ️ Found {len(existing_venues)} existing venues")
        
        # Close engine
        await engine.dispose()
        print("✅ Database initialization completed successfully!")
        
    except Exception as e:
        print(f"❌ Database initialization failed: {e}")
        import traceback
        traceback.print_exc()
        raise

if __name__ == "__main__":
    asyncio.run(init_database())