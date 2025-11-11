import os
import uuid
from functools import wraps
from datetime import datetime

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from neo4j import GraphDatabase, basic_auth
from dotenv import load_dotenv
from werkzeug.security import check_password_hash, generate_password_hash


load_dotenv()


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY", "clave_insegura")

    neo4j_uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    neo4j_user = os.getenv("NEO4J_USER", "neo4j")
    neo4j_password = os.getenv("NEO4J_PASSWORD", "password123")
    driver = GraphDatabase.driver(
        neo4j_uri, auth=basic_auth(neo4j_user, neo4j_password)
    )

    def get_user_by_email(email):
        with driver.session() as session_db:
            result = session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MATCH (u:USUARIO {mail: $email})
                    RETURN u LIMIT 1
                    """,
                    email=email,
                ).single()
            )
        return result["u"] if result else None

    def get_user_by_id(idu):
        with driver.session() as session_db:
            result = session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MATCH (u:USUARIO {idu: $idu})
                    RETURN u LIMIT 1
                    """,
                    idu=idu,
                ).single()
            )
        return result["u"] if result else None

    def register_user(data):
        with driver.session() as session_db:
            session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MERGE (u:USUARIO {mail: $mail})
                    ON CREATE SET u.idu = $idu,
                                  u.nombre = $nombre,
                                  u.password = $password,
                                  u.rol = coalesce($rol, 'Usuario'),
                                  u.created_at = datetime()
                    ON MATCH SET u.nombre = $nombre,
                                  u.password = $password,
                                  u.rol = coalesce($rol, u.rol),
                                  u.updated_at = datetime()
                    RETURN u
                    """,
                    **data,
                )
            )

    def list_posts():
        with driver.session() as session_db:
            records = session_db.execute_read(
                lambda tx: tx.run(
                    """
                    MATCH (p:POST)
                    OPTIONAL MATCH (autor_post:USUARIO)-[:PUBLICO]->(p)
                    OPTIONAL MATCH (c:COMENTARIO)-[:SOBRE]->(p)
                    WITH p,
                         autor_post,
                         collect(
                             c {
                                 .idc,
                                 .contenido,
                                 .autor_nombre,
                                 .estado,
                                 .created_at
                             }
                         ) AS comentarios
                    RETURN {
                        idp: p.idp,
                        titulo: p.titulo,
                        contenido: p.contenido,
                        tema: p.tema,
                        likes: size([(:USUARIO)-[:REACCIONO {tipo: 'like'}]->(p) | 1]),
                        dislikes: size([(:USUARIO)-[:REACCIONO {tipo: 'dislike'}]->(p) | 1]),
                        autor: autor_post { .idu, .nombre, .mail },
                        comentarios: [
                            comentario IN comentarios
                            WHERE comentario.idc IS NOT NULL AND comentario.estado = 'aprobado'
                        ]
                    } AS post
                    ORDER BY post.titulo
                    """
                ).data()
            )
        return [record["post"] for record in records]

    def get_post_with_comments(post_id, current_user_id=None):
        with driver.session() as session_db:
            record = session_db.execute_read(
                lambda tx: tx.run(
                    """
                    MATCH (p:POST {idp: $post_id})
                    OPTIONAL MATCH (autor_post:USUARIO)-[:PUBLICO]->(p)
                    OPTIONAL MATCH (c:COMENTARIO)-[:SOBRE]->(p)
                    OPTIONAL MATCH (u:USUARIO)-[:CREO]->(c)
                    WITH p,
                         autor_post,
                         collect(
                             c {
                                 .idc,
                                 .contenido,
                                 .estado,
                                 .created_at,
                                 autor: u { .idu, .nombre, .mail }
                             }
                         ) AS comentarios
                    RETURN {
                        idp: p.idp,
                        titulo: p.titulo,
                        contenido: p.contenido,
                        tema: p.tema,
                        likes: size([(:USUARIO)-[:REACCIONO {tipo: 'like'}]->(p) | 1]),
                        dislikes: size([(:USUARIO)-[:REACCIONO {tipo: 'dislike'}]->(p) | 1]),
                        autor: autor_post { .idu, .nombre, .mail },
                        comentarios_aprobados: [
                            comentario IN comentarios
                            WHERE comentario.idc IS NOT NULL AND comentario.estado = 'aprobado'
                        ],
                        comentarios_rechazados: [
                            comentario IN comentarios
                            WHERE comentario.idc IS NOT NULL AND comentario.estado = 'rechazado'
                        ]
                    } AS post
                    """,
                    post_id=post_id,
                ).single()
            )

        post = record["post"] if record else None

        if post and current_user_id:
            with driver.session() as session_db:
                reaction_record = session_db.execute_read(
                    lambda tx: tx.run(
                        """
                        MATCH (u:USUARIO {idu: $user_id})
                        MATCH (p:POST {idp: $post_id})
                        OPTIONAL MATCH (u)-[r:REACCIONO]->(p)
                        RETURN r.tipo AS tipo
                        """,
                        user_id=current_user_id,
                        post_id=post_id,
                    ).single()
                )
            post["user_reaction"] = reaction_record["tipo"] if reaction_record and reaction_record["tipo"] else None

        return post

    def create_post(data):
        with driver.session() as session_db:
            session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MATCH (u:USUARIO {idu: $user_id})
                    MERGE (p:POST {idp: $idp})
                    ON CREATE SET p.titulo = $titulo,
                                  p.contenido = $contenido,
                                  p.tema = $tema,
                                  p.likes = 0,
                                  p.dislikes = 0,
                                  p.created_at = datetime()
                    ON MATCH SET p.titulo = $titulo,
                                  p.contenido = $contenido,
                                  p.tema = $tema,
                                  p.updated_at = datetime()
                    MERGE (u)-[:PUBLICO]->(p)
                    """,
                    **data,
                )
            )

    def create_comment(post_id, user, contenido):
        with driver.session() as session_db:
            session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MATCH (p:POST {idp: $post_id})
                    MATCH (u:USUARIO {idu: $user_id})
                    MERGE (c:COMENTARIO {idc: $comment_id})
                    ON CREATE SET c.contenido = $contenido,
                                  c.estado = 'pendiente',
                                  c.created_at = datetime(),
                                  c.autor_nombre = $autor_nombre
                    MERGE (u)-[:CREO]->(c)
                    MERGE (c)-[:SOBRE]->(p)
                    """,
                    post_id=post_id,
                    user_id=user["idu"],
                    comment_id=str(uuid.uuid4()),
                    contenido=contenido,
                    autor_nombre=user["nombre"],
                )
            )

    def toggle_reaction(post_id, user_id, reaction_type):
        if reaction_type not in {"like", "dislike"}:
            raise ValueError("Tipo de reacción inválido")

        opposite = "dislike" if reaction_type == "like" else "like"

        with driver.session() as session_db:
            session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MATCH (u:USUARIO {idu: $user_id})
                    MATCH (p:POST {idp: $post_id})
                    OPTIONAL MATCH (u)-[rel_actual:REACCIONO {tipo: $reaction_type}]->(p)
                    OPTIONAL MATCH (u)-[rel_opuesto:REACCIONO {tipo: $opposite_type}]->(p)
                    WITH u, p, rel_actual, rel_opuesto
                    FOREACH (_ IN CASE WHEN rel_actual IS NOT NULL THEN [1] ELSE [] END |
                        DELETE rel_actual
                    )
                    FOREACH (_ IN CASE WHEN rel_actual IS NULL THEN [1] ELSE [] END |
                        DELETE rel_opuesto
                        CREATE (u)-[:REACCIONO {tipo: $reaction_type, created_at: datetime()}]->(p)
                    )
                    """,
                    user_id=user_id,
                    post_id=post_id,
                    reaction_type=reaction_type,
                    opposite_type=opposite,
                )
            )

    def list_pending_comments():
        with driver.session() as session_db:
            records = session_db.execute_read(
                lambda tx: tx.run(
                    """
                    MATCH (c:COMENTARIO {estado: 'pendiente'})-[:SOBRE]->(p:POST)
                    OPTIONAL MATCH (u:USUARIO)-[:CREO]->(c)
                    RETURN c {
                        .idc,
                        .contenido,
                        .created_at,
                        .estado,
                        post: p { .idp, .titulo },
                        autor: u { .idu, .nombre, .mail }
                    } AS comment
                    ORDER BY c.created_at ASC
                    """
                ).data()
            )
        return [record["comment"] for record in records]

    def update_comment_state(comment_id, new_state):
        with driver.session() as session_db:
            session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MATCH (c:COMENTARIO {idc: $comment_id})
                    SET c.estado = $estado,
                        c.updated_at = datetime()
                    """,
                    comment_id=comment_id,
                    estado=new_state,
                )
            )

    def delete_comment(comment_id):
        with driver.session() as session_db:
            session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MATCH (c:COMENTARIO {idc: $comment_id})
                    DETACH DELETE c
                    """,
                    comment_id=comment_id,
                )
            )

    def list_users():
        with driver.session() as session_db:
            records = session_db.execute_read(
                lambda tx: tx.run(
                    """
                    MATCH (u:USUARIO)
                    RETURN u {
                        .idu,
                        .nombre,
                        .mail,
                        .rol,
                        .created_at,
                        .updated_at
                    } AS user
                    ORDER BY toLower(u.nombre)
                    """
                ).data()
            )
        return [record["user"] for record in records]

    def update_user_admin(user_id, data):
        with driver.session() as session_db:
            session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MATCH (u:USUARIO {idu: $idu})
                    SET u.nombre = $nombre,
                        u.mail = $mail,
                        u.rol = $rol,
                        u.updated_at = datetime()
                    WITH u
                    FOREACH (_ IN CASE WHEN $password IS NULL THEN [] ELSE [1] END |
                        SET u.password = $password
                    )
                    RETURN u
                    """,
                    idu=user_id,
                    nombre=data["nombre"],
                    mail=data["mail"],
                    rol=data["rol"],
                    password=data.get("password"),
                )
            )

    def delete_user_admin(user_id):
        with driver.session() as session_db:
            session_db.execute_write(
                lambda tx: tx.run(
                    """
                    MATCH (u:USUARIO {idu: $idu})
                    DETACH DELETE u
                    """,
                    idu=user_id,
                )
            )

    def count_admins():
        with driver.session() as session_db:
            result = session_db.execute_read(
                lambda tx: tx.run(
                    """
                    MATCH (u:USUARIO {rol: 'Administrador'})
                    RETURN count(u) AS total
                    """
                ).single()
            )
        return result["total"] if result else 0

    def login_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if "user_id" not in session:
                flash("Inicia sesión para continuar.", "warning")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped_view

    def admin_required(view):
        @wraps(view)
        def wrapped_admin_view(*args, **kwargs):
            if "user_role" not in session or session.get("user_role") != "Administrador":
                flash("No tienes permisos para acceder a esta sección.", "danger")
                return redirect(url_for("index"))
            return view(*args, **kwargs)

        return wrapped_admin_view

    @app.template_filter("format_datetime")
    def format_datetime(value):
        if not value:
            return "—"

        if hasattr(value, "to_native"):
            value = value.to_native()

        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S")

        if isinstance(value, str):
            try:
                normalized = value.replace("Z", "+00:00")
                parsed = datetime.fromisoformat(normalized)
                return parsed.strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                return value

        return str(value)

    @app.context_processor
    def inject_user():
        return {
            "current_user": {
                "idu": session.get("user_id"),
                "nombre": session.get("user_name"),
                "rol": session.get("user_role"),
            }
        }

    @app.route("/")
    @login_required
    def index():
        posts = list_posts()
        return render_template("dashboard.html", posts=posts)

    @app.route("/posts/nuevo", methods=["GET", "POST"])
    @login_required
    def create_post_view():
        if request.method == "POST":
            titulo = request.form.get("titulo", "").strip()
            contenido = request.form.get("contenido", "").strip()
            tema = request.form.get("tema", "").strip()

            if not titulo or not contenido or not tema:
                flash("Título, contenido y tema son obligatorios.", "warning")
                return redirect(url_for("create_post_view"))

            user_node = get_user_by_id(session["user_id"])
            if not user_node:
                flash("No se encontró al usuario en la base de datos.", "danger")
                return redirect(url_for("create_post_view"))

            create_post(
                {
                    "user_id": user_node._properties.get("idu"),
                    "idp": str(uuid.uuid4()),
                    "titulo": titulo,
                    "contenido": contenido,
                    "tema": tema,
                }
            )
            flash("Post creado correctamente.", "success")
            return redirect(url_for("index"))

        return render_template("post_form.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user_node = get_user_by_email(email)
            if not user_node:
                flash("Correo no registrado.", "danger")
                return redirect(url_for("login"))

            user = user_node._properties
            stored_password = user.get("password")
            if not stored_password:
                flash(
                    "El usuario no tiene contraseña configurada. Contacta al administrador.",
                    "danger",
                )
                return redirect(url_for("login"))

            if check_password_hash(stored_password, password):
                session["user_id"] = user.get("idu")
                session["user_name"] = user.get("nombre")
                session["user_role"] = user.get("rol", "Usuario")
                flash(f"Bienvenido {user.get('nombre')}", "success")
                return redirect(url_for("index"))

            flash("Credenciales incorrectas.", "danger")

        return render_template("login.html")

    @app.route("/logout")
    def logout():
        session.clear()
        flash("Sesión cerrada correctamente.", "info")
        return redirect(url_for("login"))

    @app.route("/registro", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            nombre = request.form.get("nombre", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            rol = request.form.get("rol", "Usuario")

            if not nombre or not email or not password:
                flash("Todos los campos son obligatorios.", "warning")
                return redirect(url_for("register"))

            existing = get_user_by_email(email)
            if existing:
                flash("Ya existe un usuario con ese correo.", "danger")
                return redirect(url_for("register"))

            hashed_password = generate_password_hash(password)
            register_user(
                {
                    "idu": str(uuid.uuid4()),
                    "nombre": nombre,
                    "mail": email,
                    "password": hashed_password,
                    "rol": rol,
                }
            )
            flash("Usuario creado correctamente. Puedes iniciar sesión.", "success")
            return redirect(url_for("login"))

        return render_template("register.html")

    @app.route("/posts/<post_id>")
    @login_required
    def post_detail(post_id):
        post = get_post_with_comments(post_id, session["user_id"])
        if not post:
            flash("El post no existe.", "danger")
            return redirect(url_for("index"))
        return render_template("post_detail.html", post=post)

    @app.route("/posts/<post_id>/comentar", methods=["POST"])
    @login_required
    def comment_post(post_id):
        contenido = request.form.get("contenido", "").strip()
        if not contenido:
            flash("El comentario no puede estar vacío.", "warning")
            return redirect(url_for("post_detail", post_id=post_id))

        user = get_user_by_id(session["user_id"])
        if not user:
            flash("No se encontró al usuario en la base de datos.", "danger")
            return redirect(url_for("post_detail", post_id=post_id))

        create_comment(post_id, user._properties, contenido)
        flash("Comentario enviado. Espera la aprobación del administrador.", "info")
        return redirect(url_for("post_detail", post_id=post_id))

    @app.route("/posts/<post_id>/reaccion", methods=["POST"])
    @login_required
    def react_post(post_id):
        reaction = request.form.get("reaction")
        if reaction not in {"like", "dislike"}:
            flash("Reacción inválida.", "warning")
            return redirect(url_for("post_detail", post_id=post_id))

        post = get_post_with_comments(post_id, session["user_id"])
        if not post:
            flash("El post no existe.", "danger")
            return redirect(url_for("index"))

        previous_reaction = post.get("user_reaction")
        toggle_reaction(post_id, session["user_id"], reaction)
        updated = get_post_with_comments(post_id, session["user_id"])
        current_reaction = updated.get("user_reaction") if updated else None

        if current_reaction == reaction:
            mensaje = "Like registrado." if reaction == "like" else "Dislike registrado."
        elif previous_reaction == reaction:
            mensaje = "Reacción retirada."
        else:
            mensaje = "Preferencia actualizada."

        flash(mensaje, "success")
        return redirect(url_for("post_detail", post_id=post_id))

    @app.route("/admin/comentarios")
    @login_required
    @admin_required
    def admin_comments():
        comments = list_pending_comments()
        return render_template("admin_pending.html", comments=comments)

    @app.route("/admin/comentarios/<comment_id>/aprobar", methods=["POST"])
    @login_required
    @admin_required
    def approve_comment(comment_id):
        update_comment_state(comment_id, "aprobado")
        flash("Comentario aprobado.", "success")
        return redirect(url_for("admin_comments"))

    @app.route("/admin/comentarios/<comment_id>/rechazar", methods=["POST"])
    @login_required
    @admin_required
    def reject_comment(comment_id):
        update_comment_state(comment_id, "rechazado")
        flash("Comentario rechazado.", "warning")
        return redirect(url_for("admin_comments"))

    @app.route("/admin/comentarios/<comment_id>/eliminar", methods=["POST"])
    @login_required
    @admin_required
    def delete_comment_route(comment_id):
        delete_comment(comment_id)
        flash("Comentario eliminado.", "info")
        return redirect(url_for("admin_comments"))

    @app.route("/admin/usuarios")
    @login_required
    @admin_required
    def admin_users():
        users = list_users()
        return render_template("admin_users.html", users=users)

    @app.route("/admin/usuarios/nuevo", methods=["GET", "POST"])
    @login_required
    @admin_required
    def admin_create_user():
        if request.method == "POST":
            nombre = request.form.get("nombre", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            rol = request.form.get("rol", "Usuario")

            if not nombre or not email or not password:
                flash("Nombre, correo y contraseña son obligatorios.", "warning")
                return redirect(url_for("admin_create_user"))

            if rol not in {"Administrador", "Usuario"}:
                rol = "Usuario"

            existing = get_user_by_email(email)
            if existing:
                flash("Ya existe un usuario con ese correo.", "danger")
                return redirect(url_for("admin_create_user"))

            register_user(
                {
                    "idu": str(uuid.uuid4()),
                    "nombre": nombre,
                    "mail": email,
                    "password": generate_password_hash(password),
                    "rol": rol,
                }
            )
            flash("Usuario creado correctamente.", "success")
            return redirect(url_for("admin_users"))

        return render_template("admin_user_form.html", user=None, mode="create")

    @app.route("/admin/usuarios/<user_id>/editar", methods=["GET", "POST"])
    @login_required
    @admin_required
    def admin_edit_user(user_id):
        user_node = get_user_by_id(user_id)
        if not user_node:
            flash("El usuario no existe.", "danger")
            return redirect(url_for("admin_users"))

        user = dict(user_node._properties)

        if request.method == "POST":
            nombre = request.form.get("nombre", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            rol = request.form.get("rol", "Usuario")

            if not nombre or not email:
                flash("Nombre y correo son obligatorios.", "warning")
                return redirect(url_for("admin_edit_user", user_id=user_id))

            if rol not in {"Administrador", "Usuario"}:
                rol = "Usuario"

            email_owner = get_user_by_email(email)
            if email_owner and email_owner._properties.get("idu") != user_id:
                flash("Ese correo ya pertenece a otro usuario.", "danger")
                return redirect(url_for("admin_edit_user", user_id=user_id))

            hashed_password = generate_password_hash(password) if password else None

            update_user_admin(
                user_id,
                {
                    "nombre": nombre,
                    "mail": email,
                    "rol": rol,
                    "password": hashed_password,
                },
            )
            flash("Usuario actualizado correctamente.", "success")
            return redirect(url_for("admin_users"))

        return render_template("admin_user_form.html", user=user, mode="edit")

    @app.route("/admin/usuarios/<user_id>/eliminar", methods=["POST"])
    @login_required
    @admin_required
    def admin_delete_user(user_id):
        if session.get("user_id") == user_id:
            flash("No puedes eliminar tu propia cuenta desde aquí.", "warning")
            return redirect(url_for("admin_users"))

        user_node = get_user_by_id(user_id)
        if not user_node:
            flash("El usuario no existe.", "danger")
            return redirect(url_for("admin_users"))

        user = user_node._properties

        if user.get("rol") == "Administrador":
            if count_admins() <= 1:
                flash("No puedes eliminar al último administrador.", "warning")
                return redirect(url_for("admin_users"))

        delete_user_admin(user_id)
        flash("Usuario eliminado.", "info")
        return redirect(url_for("admin_users"))

    @app.teardown_appcontext
    def close_driver(exception=None):
        if driver:
            driver.close()

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)

