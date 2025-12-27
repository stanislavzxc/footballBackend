"""
Excel экспорт/импорт статистики игроков - админ API
"""
import io
import pandas as pd
from datetime import datetime
from typing import List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from database import get_db, User, UserStats, Registration, Match, MatchResult, RegistrationType
from logger import api_logger, log_exception
from .auth import verify_admin

router = APIRouter(prefix="/excel", tags=["admin-excel"])


@router.get("/export-stats")
async def export_player_stats(
    admin_id: int = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Экспорт статистики игроков в Excel"""
    api_logger.info(f"Admin {admin.id} exporting player statistics to Excel")
    
    try:
        # Получаем всех пользователей со статистикой
        stmt = (
            select(User, UserStats)
            .outerjoin(UserStats, User.id == UserStats.user_id)
            .order_by(User.username)
        )
        result = await db.execute(stmt)
        users_with_stats = result.all()
        
        # Формируем данные для Excel
        excel_data = []
        for user, stats in users_with_stats:
            # Подсчитываем дополнительную статистику
            # Общее количество матчей (включая резерв)
            total_registrations_stmt = select(func.count(Registration.id)).where(
                Registration.user_id == user.id
            )
            total_reg_result = await db.execute(total_registrations_stmt)
            total_registrations = total_reg_result.scalar() or 0
            
            # Матчи не в счет (резерв)
            reserve_count_stmt = select(func.count(Registration.id)).where(
                Registration.user_id == user.id,
                Registration.type == RegistrationType.reserve
            )
            reserve_result = await db.execute(reserve_count_stmt)
            reserve_count = reserve_result.scalar() or 0
            
            excel_data.append({
                'Игрок': f"@{user.username}" if user.username else user.full_name or "Unknown",
                'В': stats.wins if stats else 0,
                'Н': stats.draws if stats else 0,
                'П': stats.losses if stats else 0,
                'MVP': stats.mvp_count if stats else 0,
                'ГОЛ': stats.best_goal_count if stats else 0,
                'СЕЙВ': stats.best_save_count if stats else 0,
                'Игры не в счёт': reserve_count,
                'Всего игр': stats.total_matches if stats else 0
            })
        
        # Создаем DataFrame
        df = pd.DataFrame(excel_data)
        
        # Создаем Excel файл в памяти
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, sheet_name='Статистика игроков', index=False)
            
            # Настраиваем ширину колонок
            worksheet = writer.sheets['Статистика игроков']
            for column in worksheet.columns:
                max_length = 0
                column_letter = column[0].column_letter
                for cell in column:
                    try:
                        if len(str(cell.value)) > max_length:
                            max_length = len(str(cell.value))
                    except:
                        pass
                adjusted_width = min(max_length + 2, 50)
                worksheet.column_dimensions[column_letter].width = adjusted_width
        
        # Проверяем что файл создался корректно
        file_size = output.tell()
        if file_size == 0:
            api_logger.error("Generated Excel file is empty")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Generated file is empty"
            )
        
        # Генерируем имя файла с датой
        filename = f"football_stats_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        
        api_logger.info(f"Excel export completed: {len(excel_data)} players exported, file size: {file_size} bytes")
        
        # Читаем содержимое файла
        output.seek(0)
        file_content = output.read()
        
        return StreamingResponse(
            io.BytesIO(file_content),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "Content-Length": str(len(file_content)),
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache", 
                "Expires": "0",
                "X-Content-Type-Options": "nosniff",
                "Access-Control-Expose-Headers": "Content-Disposition, Content-Type, Content-Length"
            }
        )
        
    except Exception as e:
        log_exception(api_logger, f"Error exporting player statistics to Excel", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to export statistics: {str(e)}"
        )


@router.post("/import-stats")
async def import_player_stats(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(verify_admin)
):
    """Импорт статистики игроков из Excel"""
    api_logger.info(f"Admin {admin.id} importing player statistics from Excel")
    api_logger.info(f"Request started at: {datetime.now()}")
    
    try:
        # Проверяем, что файл был загружен
        if not file:
            api_logger.error("No file provided in request")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No file provided in request"
            )
        
        api_logger.info(f"File received: {file}")
        api_logger.info(f"File type: {type(file)}")
        
        # Проверяем атрибуты файла
        try:
            api_logger.info(f"File attributes: filename={getattr(file, 'filename', 'N/A')}")
            api_logger.info(f"File content_type: {getattr(file, 'content_type', 'N/A')}")
            api_logger.info(f"File size: {getattr(file, 'size', 'N/A')}")
        except Exception as attr_e:
            api_logger.warning(f"Could not get file attributes: {attr_e}")
        
        api_logger.info(f"File info: name={file.filename}, content_type={file.content_type}, size={file.size if hasattr(file, 'size') else 'unknown'}")
        
        # Проверяем имя файла
        if not file.filename:
            api_logger.error("File has no filename")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File must have a filename"
            )
        
        api_logger.info(f"Processing file: {file.filename}")
        
        # Проверяем тип файла
        if not file.filename.lower().endswith(('.xlsx', '.xls')):
            api_logger.error(f"Invalid file type: {file.filename}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File must be an Excel file (.xlsx or .xls), got: {file.filename}"
            )
        
        # Проверяем content-type если доступен
        if hasattr(file, 'content_type') and file.content_type:
            api_logger.info(f"File content type: {file.content_type}")
            valid_content_types = [
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                'application/vnd.ms-excel',
                'application/octet-stream'  # Иногда браузеры отправляют этот тип
            ]
            if file.content_type not in valid_content_types:
                api_logger.warning(f"Unexpected content type: {file.content_type}, but proceeding...")
        
        # Читаем Excel файл
        try:
            api_logger.info("Starting to read file contents...")
            contents = await file.read()
            api_logger.info(f"File read successfully. Size: {len(contents)} bytes")
            
            if len(contents) == 0:
                api_logger.error("File is empty after reading")
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Uploaded file is empty"
                )
            
            # Базовая проверка на Excel файл (проверяем магические байты)
            if file.filename.lower().endswith('.xlsx'):
                # XLSX файлы начинаются с ZIP signature
                if not contents.startswith(b'PK'):
                    api_logger.error("File doesn't appear to be a valid XLSX file (missing ZIP signature)")
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="File doesn't appear to be a valid XLSX file"
                    )
            elif file.filename.lower().endswith('.xls'):
                # XLS файлы имеют специфичную структуру
                if not (contents.startswith(b'\xd0\xcf\x11\xe0') or contents.startswith(b'\x09\x08')):
                    api_logger.error("File doesn't appear to be a valid XLS file")
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="File doesn't appear to be a valid XLS file"
                    )
        except HTTPException:
            raise
        except Exception as e:
            api_logger.error(f"Failed to read file contents: {str(e)}")
            api_logger.error(f"Exception type: {type(e).__name__}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to read file: {str(e)}"
            )
        
        try:
            api_logger.info("Attempting to read Excel file with pandas...")
            api_logger.info(f"Pandas read started at: {datetime.now()}")
            
            # Создаем BytesIO объект и пытаемся прочитать
            excel_buffer = io.BytesIO(contents)
            
            # Пробуем разные способы чтения
            df = None
            read_methods = [
                lambda: pd.read_excel(excel_buffer, engine='openpyxl'),
                lambda: pd.read_excel(excel_buffer, engine='xlrd') if file.filename.endswith('.xls') else None,
                lambda: pd.read_excel(excel_buffer)  # Автоопределение движка
            ]
            
            for i, method in enumerate(read_methods):
                if method is None:
                    continue
                    
                try:
                    excel_buffer.seek(0)  # Сбрасываем позицию
                    df = method()
                    api_logger.info(f"Successfully read Excel file using method {i+1}")
                    break
                except Exception as method_e:
                    api_logger.warning(f"Method {i+1} failed: {str(method_e)}")
                    continue
            
            if df is None:
                raise Exception("All read methods failed")
            
            api_logger.info(f"Pandas read completed at: {datetime.now()}")
            api_logger.info(f"Excel file read successfully. Shape: {df.shape}")
            api_logger.info(f"Columns: {list(df.columns)}")
            
            if df.empty:
                api_logger.error("DataFrame is empty")
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Excel file is empty or has no data"
                )
        except HTTPException:
            raise
        except Exception as e:
            api_logger.error(f"Failed to read Excel file: {str(e)}")
            api_logger.error(f"Exception type: {type(e).__name__}")
            import traceback
            api_logger.error(f"Traceback: {traceback.format_exc()}")
            
            # Дополнительная диагностика
            api_logger.error(f"File size: {len(contents)} bytes")
            api_logger.error(f"First 100 bytes: {contents[:100]}")
            
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to read Excel file: {str(e)}. Make sure it's a valid Excel file with .xlsx or .xls extension."
            )
        
        # Определяем колонку с игроками (может быть 'Игрок' или 'Unnamed: 0')
        player_column = None
        if 'Игрок' in df.columns:
            player_column = 'Игрок'
        elif 'Unnamed: 0' in df.columns:
            player_column = 'Unnamed: 0'
        else:
            # Ищем первую колонку, которая содержит имена игроков (начинающиеся с @)
            for col in df.columns:
                if df[col].dtype == 'object':
                    sample_values = df[col].dropna().astype(str).head(5)
                    if any(str(val).startswith('@') for val in sample_values):
                        player_column = col
                        break
        
        if not player_column:
            api_logger.error("Could not find player column")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Could not find player column. Expected column with player names starting with '@'"
            )
        
        api_logger.info(f"Using player column: {player_column}")
        
        # Проверяем наличие необходимых колонок
        required_columns = ['В', 'Н', 'П', 'MVP', 'ГОЛ', 'СЕЙВ', 'Всего игр']
        api_logger.info(f"Required columns: {required_columns}")
        api_logger.info(f"Available columns: {list(df.columns)}")
        
        missing_columns = [col for col in required_columns if col not in df.columns]
        if missing_columns:
            api_logger.error(f"Missing required columns: {missing_columns}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Missing required columns: {', '.join(missing_columns)}. Available columns: {', '.join(df.columns)}"
            )
        
        updated_count = 0
        created_count = 0
        errors = []
        
        api_logger.info(f"Starting to process {len(df)} rows from Excel file")
        
        for index, row in df.iterrows():
            try:
                # Извлекаем username из колонки с игроками
                player_str = str(row[player_column]).strip()
                if player_str.startswith('@'):
                    username = player_str[1:]  # Убираем @
                else:
                    username = player_str
                
                if not username or username == 'nan' or username.lower() == 'nan':
                    errors.append(f"Row {index + 2}: Invalid player name '{player_str}'")
                    continue
                
                # Ищем пользователя
                user_stmt = select(User).where(User.username == username)
                user_result = await db.execute(user_stmt)
                user = user_result.scalar_one_or_none()
                
                # Если пользователя нет - создаем нового
                if not user:
                    api_logger.info(f"Creating new user: @{username}")
                    user = User(
                        telegram_id=0,  # Временный ID, будет обновлен при первом входе
                        username=username,
                        full_name=f"@{username}",  # Используем username как full_name
                        is_admin=False,
                        is_active=True,
                        in_channel=None
                    )
                    db.add(user)
                    await db.flush()  # Получаем ID нового пользователя
                    created_count += 1
                    api_logger.info(f"Created new user @{username} with ID {user.id}")
                else:
                    api_logger.debug(f"Found existing user @{username} with ID {user.id}")
                
                # Получаем или создаем статистику
                stats_stmt = select(UserStats).where(UserStats.user_id == user.id)
                stats_result = await db.execute(stats_stmt)
                stats = stats_result.scalar_one_or_none()
                
                if not stats:
                    stats = UserStats(user_id=user.id)
                    db.add(stats)
                
                # Безопасно извлекаем числовые значения
                def safe_int(value):
                    if pd.isna(value) or value == '' or str(value).lower() == 'nan':
                        return 0
                    try:
                        return int(float(value))
                    except (ValueError, TypeError):
                        return 0
                
                # Обновляем статистику
                stats.wins = safe_int(row['В'])
                stats.draws = safe_int(row['Н'])
                stats.losses = safe_int(row['П'])
                stats.mvp_count = safe_int(row['MVP'])
                stats.best_goal_count = safe_int(row['ГОЛ'])
                stats.best_save_count = safe_int(row['СЕЙВ'])
                stats.total_matches = safe_int(row['Всего игр'])
                
                updated_count += 1
                
            except Exception as e:
                errors.append(f"Row {index + 2}: {str(e)}")
                continue
        
        # Сохраняем изменения
        api_logger.info(f"Starting database commit at: {datetime.now()}")
        await db.commit()
        api_logger.info(f"Database commit completed at: {datetime.now()}")
        
        total_processed = updated_count + created_count
        api_logger.info(f"Excel import completed: {updated_count} players updated, {created_count} players created, {len(errors)} errors")
        api_logger.info(f"Request completed at: {datetime.now()}")
        
        message_parts = []
        if updated_count > 0:
            message_parts.append(f"обновлено {updated_count}")
        if created_count > 0:
            message_parts.append(f"создано {created_count}")
        
        message = f"Успешно обработано {total_processed} игроков"
        if message_parts:
            message += f" ({', '.join(message_parts)})"
        
        return {
            "success": True,
            "updated_count": updated_count,
            "created_count": created_count,
            "total_processed": total_processed,
            "errors": errors,
            "message": message
        }
        
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        log_exception(api_logger, f"Error importing player statistics from Excel", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to import statistics: {str(e)}"
        )


@router.get("/template")
async def download_template(
    admin_id: int = None,
    admin: User = Depends(verify_admin)
):
    """Скачать шаблон Excel файла для импорта"""
    api_logger.info(f"Admin {admin.id} downloading Excel template")
    
    try:
        # Создаем шаблон с примерными данными в том же формате что и реальные файлы
        template_data = [
            {
                'Игрок': '@example_user1',
                'В': 10,
                'Н': 5,
                'П': 3,
                'MVP': 2,
                'ГОЛ': 1,
                'СЕЙВ': 1,
                'Игры не в счёт': 2,
                'Всего игр': 18
            },
            {
                'Игрок': '@example_user2',
                'В': 8,
                'Н': 4,
                'П': 2,
                'MVP': 1,
                'ГОЛ': 0,
                'СЕЙВ': 2,
                'Игры не в счёт': 1,
                'Всего игр': 15
            }
        ]
        
        df = pd.DataFrame(template_data)
        
        # Создаем Excel файл в памяти
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, sheet_name='Шаблон', index=False)
            
            # Настраиваем ширину колонок
            worksheet = writer.sheets['Шаблон']
            for column in worksheet.columns:
                max_length = 0
                column_letter = column[0].column_letter
                for cell in column:
                    try:
                        if len(str(cell.value)) > max_length:
                            max_length = len(str(cell.value))
                    except:
                        pass
                adjusted_width = min(max_length + 2, 20)
                worksheet.column_dimensions[column_letter].width = adjusted_width
        
        # Проверяем что файл создался корректно
        file_size = output.tell()
        if file_size == 0:
            api_logger.error("Generated template file is empty")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Generated template is empty"
            )
        
        # Читаем содержимое файла
        output.seek(0)
        file_content = output.read()
        
        api_logger.info(f"Excel template created successfully, file size: {file_size} bytes")
        
        return StreamingResponse(
            io.BytesIO(file_content),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="football_stats_template.xlsx"',
                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "Content-Length": str(len(file_content)),
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0", 
                "X-Content-Type-Options": "nosniff",
                "Access-Control-Expose-Headers": "Content-Disposition, Content-Type, Content-Length"
            }
        )
        
    except Exception as e:
        log_exception(api_logger, f"Error creating Excel template", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create template: {str(e)}"
        )