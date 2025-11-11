# NeoBlog Flask + Neo4j

Aplicación web de comentarios construida con Flask y Neo4j, con autenticación, moderación y gestión de usuarios.

## Requisitos previos
- Python 3.10+
- Neo4j en ejecución (por ejemplo, contenedor Docker con Bolt en `localhost:7687`)
- Opcional: entorno virtual de Python

## Configuración
1. Crear y activar entorno virtual (opcional pero recomendado):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\activate
   ```

2. Instalar dependencias:
   ```powershell
   pip install --default-timeout=120 -r requirements.txt
   ```

3. Configurar variables de entorno creando un archivo `.env` en la raíz:
   ```env
   NEO4J_URI=bolt://localhost:7687
   NEO4J_USER=neo4j
   NEO4J_PASSWORD=password123
   FLASK_SECRET_KEY=una_clave_segura
   ```

4. Ejecutar la aplicación:
   ```powershell
   flask --app app run --debug
   ```
   Abrir el navegador en `http://127.0.0.1:5000`.

## Funcionalidades principales
- **Autenticación**: registro e inicio de sesión con contraseñas cifradas (`register`, `login` y `logout`).
- **Gestión de posts**: usuarios autenticados pueden crear posts con título, tema y contenido (`create_post_view`, `create_post`).
- **Comentarios moderados**: los comentarios enviados quedan en estado “pendiente” hasta que un administrador los aprueba o rechaza (`create_comment`, `admin_comments`, `approve_comment`, `reject_comment`).
- **Panel de moderación**: lista todos los comentarios pendientes para administradores (`admin_pending.html`).
- **Reacciones**: usuarios pueden dar like o dislike a un post (relaciones `REACCIONO`, manejadas por `toggle_reaction` y `react_post`).
- **Gestión de usuarios** (solo administradores): listado, creación, edición y eliminación de cuentas (`admin_users`, `admin_create_user`, `admin_edit_user`, `admin_delete_user`). Se impide borrar al último administrador.
- **Sección de comentarios**: muestra comentarios aprobados y los rechazados en un panel colapsable (`post_detail.html`).
- **Formato de fechas**: filtro `format_datetime` para mostrar fechas en `YYYY-MM-DD HH:MM:SS`.

## Datos iniciales
Puedes pre-cargar usuarios y posts desde Neo4j Browser. Ejemplo de creación de usuario administrador:
```cypher
CREATE (u:USUARIO {
  idu: 'admin-1',
  nombre: 'Administrador',
  mail: 'admin@example.com',
  password: '$2b$12$OWGfD/...', // hash generado con Werkzeug
  rol: 'Administrador',
  created_at: datetime()
});
```

## Estructura relevante
- `app.py`: lógica principal (Flask + Neo4j).
- `templates/`: vistas HTML con Bootstrap.
- `static/css/styles.css`: estilos personalizados.
- `requirements.txt`: dependencias de Python.

Para más detalles sobre la base Docker de Neo4j revisa `db/README.Docker.md`.
