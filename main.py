from fastapi import FastAPI, Request, HTTPException, Form, Depends
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, RedirectResponse
import httpx
import random
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
import asyncio
from contextlib import asynccontextmanager
import os
from datetime import datetime
from typing import List
from pydantic import BaseModel

# Configuración de la base de datos
DATABASE_URL = "sqlite:///./rickandmorty.db"

# SQLAlchemy setup
Base = declarative_base()

class Character(Base):
    __tablename__ = "characters"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100))
    status = Column(String(50))
    species = Column(String(100))
    character_type = Column(String(100))
    gender = Column(String(50))
    image = Column(String(500))
    episode_count = Column(Integer)

class FavoriteCharacter(Base):
    __tablename__ = "favorite_characters"
    
    id = Column(Integer, primary_key=True, index=True)
    character_id = Column(Integer, unique=True, index=True)
    name = Column(String(100))
    status = Column(String(50))
    species = Column(String(100))
    character_type = Column(String(100))
    gender = Column(String(50))
    image = Column(String(500))
    episode_count = Column(Integer)
    added_date = Column(DateTime, default=datetime.utcnow)
    notes = Column(Text, nullable=True)

# Modelo Pydantic para recibir JSON
class FavoriteRequest(BaseModel):
    character_id: int
    name: str
    status: str
    species: str
    character_type: str = ""
    gender: str
    image: str
    episode_count: int
    notes: str = ""

# Crear tablas
engine = create_engine(DATABASE_URL)
Base.metadata.create_all(bind=engine)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Dependency para obtener la sesión de la BD
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Templates y archivos estáticos
templates = Jinja2Templates(directory="templates")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    if not os.path.exists("static"):
        os.makedirs("static")
    yield
    # Shutdown
    pass

# FastAPI app
app = FastAPI(
    title="Rick and Morty API Consumer",
    lifespan=lifespan
)

app.mount("/static", StaticFiles(directory="static"), name="static")

# Cliente HTTP para la API externa
client = httpx.AsyncClient()

# Función para obtener personajes de la API
async def get_characters_from_api(limit: int = 20):
    try:
        # Obtener personajes aleatorios (la API tiene 826 personajes)
        character_ids = []
        attempts = 0
        max_attempts = limit * 2
        
        while len(character_ids) < limit and attempts < max_attempts:
            random_id = random.randint(1, 826)
            if random_id not in character_ids:
                character_ids.append(random_id)
            attempts += 1
        
        if not character_ids:
            return []
            
        ids_str = ",".join(map(str, character_ids))
        
        response = await client.get(f"https://rickandmortyapi.com/api/character/{ids_str}")
        
        if response.status_code == 200:
            data = response.json()
            # Si es solo un personaje, lo convertimos en lista
            if isinstance(data, dict):
                return [data]
            return data
        else:
            print(f"API returned status: {response.status_code}")
            return []
    except Exception as e:
        print(f"Error fetching characters: {e}")
        return []

# Función para guardar personajes en la base de datos
def save_characters_to_db(characters):
    db = SessionLocal()
    try:
        for char in characters:
            # Verificar si el personaje ya existe
            existing_char = db.query(Character).filter(Character.id == char['id']).first()
            
            if not existing_char:
                character = Character(
                    id=char['id'],
                    name=char['name'],
                    status=char['status'],
                    species=char['species'],
                    character_type=char.get('type', ''),
                    gender=char['gender'],
                    image=char['image'],
                    episode_count=len(char.get('episode', []))
                )
                db.add(character)
        
        db.commit()
        print(f"Saved {len(characters)} characters to database")
    except Exception as e:
        print(f"Error saving to database: {e}")
        db.rollback()
    finally:
        db.close()

# Ruta principal - Página de inicio con todos los personajes
@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request, limit: int = 12):
    try:
        # Obtener personajes de la API
        characters = await get_characters_from_api(limit)
        
        if characters:
            # Guardar en la base de datos (de forma síncrona)
            save_characters_to_db(characters)
        
        # También obtener personajes de la base de datos para mostrar
        db = SessionLocal()
        db_characters = db.query(Character).limit(limit).all()
        
        # Obtener estadísticas para el navbar
        total_favorites = db.query(FavoriteCharacter).count()
        db.close()
        
        # Convertir objetos de BD a diccionarios para el template
        characters_to_show = []
        if characters:
            characters_to_show = characters
        elif db_characters:
            characters_to_show = [
                {
                    'id': char.id,
                    'name': char.name,
                    'status': char.status,
                    'species': char.species,
                    'type': char.character_type,
                    'gender': char.gender,
                    'image': char.image,
                    'episode_count': char.episode_count
                }
                for char in db_characters
            ]
        
        return templates.TemplateResponse(
            "personajes.html",
            {
                "request": request,
                "characters": characters_to_show,
                "total_characters": len(characters_to_show),
                "total_favorites": total_favorites,
                "limit": limit,
                "current_page": "home"
            }
        )
    except Exception as e:
        print(f"Error in read_root: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Ruta para buscar personajes por nombre
@app.get("/search", response_class=HTMLResponse)
async def search_characters(request: Request, name: str = ""):
    try:
        all_characters = []
        
        if name:
            # Buscar en la API
            try:
                response = await client.get(f"https://rickandmortyapi.com/api/character/?name={name}")
                
                if response.status_code == 200:
                    data = response.json()
                    characters = data.get('results', [])
                    
                    if characters:
                        save_characters_to_db(characters)
                        all_characters.extend(characters)
            except Exception as e:
                print(f"Error searching API: {e}")
            
            # También buscar en la base de datos
            db = SessionLocal()
            db_characters = db.query(Character).filter(Character.name.ilike(f"%{name}%")).all()
            total_favorites = db.query(FavoriteCharacter).count()
            db.close()
            
            # Convertir y agregar personajes de BD que no estén ya en la lista
            for char in db_characters:
                if not any(c.get('id') == char.id for c in all_characters):
                    all_characters.append({
                        'id': char.id,
                        'name': char.name,
                        'status': char.status,
                        'species': char.species,
                        'type': char.character_type,
                        'gender': char.gender,
                        'image': char.image,
                        'episode_count': char.episode_count
                    })
        else:
            db = SessionLocal()
            total_favorites = db.query(FavoriteCharacter).count()
            db.close()
        
        return templates.TemplateResponse(
            "personajes.html",
            {
                "request": request,
                "characters": all_characters,
                "total_characters": len(all_characters),
                "total_favorites": total_favorites,
                "search_term": name,
                "current_page": "search"
            }
        )
    except Exception as e:
        print(f"Error in search_characters: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Ruta para agregar a favoritos - VERSIÓN CORREGIDA (JSON)
@app.post("/favorites/add")
async def add_to_favorites(favorite_data: FavoriteRequest):
    db = SessionLocal()
    try:
        print(f"Recibiendo favorito: {favorite_data.name} (ID: {favorite_data.character_id})")
        
        # Verificar si ya existe en favoritos
        existing_favorite = db.query(FavoriteCharacter).filter(
            FavoriteCharacter.character_id == favorite_data.character_id
        ).first()
        
        if existing_favorite:
            return {"success": False, "message": "¡Este personaje ya está en tus favoritos!"}
        
        # Validar datos requeridos
        if not all([favorite_data.character_id, favorite_data.name, favorite_data.status, 
                   favorite_data.species, favorite_data.gender, favorite_data.image]):
            return {"success": False, "message": "Faltan datos requeridos del personaje"}
        
        # Crear nuevo favorito
        favorite = FavoriteCharacter(
            character_id=favorite_data.character_id,
            name=favorite_data.name,
            status=favorite_data.status,
            species=favorite_data.species,
            character_type=favorite_data.character_type or "",
            gender=favorite_data.gender,
            image=favorite_data.image,
            episode_count=favorite_data.episode_count,
            notes=favorite_data.notes,
            added_date=datetime.utcnow()
        )
        
        db.add(favorite)
        db.commit()
        
        print(f"Favorito agregado exitosamente: {favorite_data.name} (ID: {favorite_data.character_id})")
        return {"success": True, "message": "¡Personaje agregado a favoritos!"}
        
    except Exception as e:
        db.rollback()
        print(f"Error al agregar favorito: {str(e)}")
        return {"success": False, "message": f"Error del servidor: {str(e)}"}
    finally:
        db.close()

# Ruta para ver favoritos
@app.get("/favorites", response_class=HTMLResponse)
async def view_favorites(request: Request):
    db = SessionLocal()
    try:
        favorites = db.query(FavoriteCharacter).order_by(
            FavoriteCharacter.added_date.desc()
        ).all()
        
        total_favorites = len(favorites)
        
        return templates.TemplateResponse(
            "favorites.html",
            {
                "request": request,
                "favorites": favorites,
                "total_favorites": total_favorites,
                "current_page": "favorites"
            }
        )
    finally:
        db.close()

# Ruta para eliminar de favoritos
@app.delete("/favorites/remove/{favorite_id}")
async def remove_from_favorites(favorite_id: int):
    db = SessionLocal()
    try:
        favorite = db.query(FavoriteCharacter).filter(
            FavoriteCharacter.id == favorite_id
        ).first()
        
        if not favorite:
            return {"success": False, "message": "Favorito no encontrado"}
        
        db.delete(favorite)
        db.commit()
        
        return {"success": True, "message": "Personaje eliminado de favoritos"}
        
    except Exception as e:
        db.rollback()
        return {"success": False, "message": f"Error: {str(e)}"}
    finally:
        db.close()

# Ruta para actualizar notas del favorito
@app.put("/favorites/update_notes/{favorite_id}")
async def update_favorite_notes(favorite_id: int, notes: str = Form(...)):
    db = SessionLocal()
    try:
        favorite = db.query(FavoriteCharacter).filter(
            FavoriteCharacter.id == favorite_id
        ).first()
        
        if not favorite:
            return {"success": False, "message": "Favorito no encontrado"}
        
        favorite.notes = notes
        db.commit()
        
        return {"success": True, "message": "Notas actualizadas correctamente"}
        
    except Exception as e:
        db.rollback()
        return {"success": False, "message": f"Error: {str(e)}"}
    finally:
        db.close()

# Ruta para eliminar TODOS los favoritos
@app.delete("/favorites/clear_all")
async def clear_all_favorites():
    db = SessionLocal()
    try:
        # Contar cuántos favoritos había
        count_before = db.query(FavoriteCharacter).count()
        
        # Eliminar todos los favoritos
        db.query(FavoriteCharacter).delete()
        db.commit()
        
        return {
            "success": True, 
            "message": f"Se eliminaron {count_before} favoritos correctamente",
            "deleted_count": count_before
        }
        
    except Exception as e:
        db.rollback()
        return {"success": False, "message": f"Error: {str(e)}"}
    finally:
        db.close()

# Ruta API para obtener estadísticas
@app.get("/api/stats")
async def get_stats():
    db = SessionLocal()
    try:
        total_chars = db.query(Character).count()
        alive_chars = db.query(Character).filter(Character.status == 'Alive').count()
        human_chars = db.query(Character).filter(Character.species == 'Human').count()
        total_favorites = db.query(FavoriteCharacter).count()
        
        return {
            "total_characters": total_chars,
            "alive_characters": alive_chars,
            "human_characters": human_chars,
            "total_favorites": total_favorites
        }
    except Exception as e:
        print(f"Error getting stats: {e}")
        return {
            "total_characters": 0,
            "alive_characters": 0,
            "human_characters": 0,
            "total_favorites": 0
        }
    finally:
        db.close()

# Ruta de administración - CRUD completo
@app.get("/admin", response_class=HTMLResponse)
async def admin_panel(request: Request):
    db = SessionLocal()
    try:
        # Obtener todas las estadísticas
        total_characters = db.query(Character).count()
        total_favorites = db.query(FavoriteCharacter).count()
        recent_favorites = db.query(FavoriteCharacter).order_by(
            FavoriteCharacter.added_date.desc()
        ).limit(10).all()
        
        return templates.TemplateResponse(
            "admin.html",
            {
                "request": request,
                "total_characters": total_characters,
                "total_favorites": total_favorites,
                "recent_favorites": recent_favorites,
                "current_page": "admin"
            }
        )
    finally:
        db.close()

# Ruta de salud
@app.get("/health")
async def health_check():
    return {"status": "healthy", "message": "Rick and Morty API is running!"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)