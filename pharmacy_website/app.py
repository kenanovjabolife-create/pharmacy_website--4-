# -*- coding: utf-8 -*-
"""
موقع صيدلية إلكتروني - Flask Application
==========================================
تطبيق ويب متكامل لصيدلية يشمل:
- عرض الأدوية والمنتجات مع البحث والتصنيف
- سلة مشتريات
- نظام تسجيل دخول وإنشاء حساب للعملاء
- لوحة تحكم للإدارة (إضافة/تعديل/حذف المنتجات)
- إدارة الطلبات
"""

import os
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, redirect, url_for,
    request, flash, session, abort
)
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager, UserMixin, login_user,
    login_required, logout_user, current_user
)
from werkzeug.security import generate_password_hash, check_password_hash

# ----------------------------------------------------------------------
# إعدادات التطبيق
# ----------------------------------------------------------------------
basedir = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'change-this-secret-key-in-production')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'pharmacy.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# ------------------------------------------------------------------
# وحدة العملة المعروضة في كل الموقع — غيّرها من هنا فقط
# أمثلة: 'ر.س' (ريال سعودي), 'د.إ' (درهم إماراتي), 'ج.م' (جنيه مصري),
#        'د.ك' (دينار كويتي), '$' (دولار), '€' (يورو)
# ------------------------------------------------------------------
app.config['CURRENCY_SYMBOL'] = 'ر.س'

db = SQLAlchemy(app)

login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'يجب تسجيل الدخول للوصول لهذه الصفحة'
login_manager.login_message_category = 'warning'


# ----------------------------------------------------------------------
# النماذج (Models)
# ----------------------------------------------------------------------
class User(UserMixin, db.Model):
    """نموذج المستخدم (عميل أو مدير)"""
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    phone = db.Column(db.String(20), nullable=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    orders = db.relationship('Order', backref='customer', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Category(db.Model):
    """تصنيف المنتجات (مثل: مسكنات، فيتامينات، عناية بالبشرة...)"""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    products = db.relationship('Product', backref='category', lazy=True)


class Product(db.Model):
    """نموذج المنتج / الدواء"""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    price = db.Column(db.Float, nullable=False)
    stock = db.Column(db.Integer, default=0)
    image_url = db.Column(db.String(300), nullable=True)
    requires_prescription = db.Column(db.Boolean, default=False)
    category_id = db.Column(db.Integer, db.ForeignKey('category.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def in_stock(self):
        return self.stock > 0


class Order(db.Model):
    """نموذج الطلب"""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    total_price = db.Column(db.Float, nullable=False, default=0)
    status = db.Column(db.String(50), default='قيد المعالجة')
    address = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    items = db.relationship('OrderItem', backref='order', lazy=True, cascade="all, delete-orphan")


class OrderItem(db.Model):
    """عنصر داخل الطلب"""
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('order.id'), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=False)
    product_name = db.Column(db.String(200), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(db.Float, nullable=False)

    product = db.relationship('Product')


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


@app.context_processor
def inject_currency():
    """إتاحة رمز العملة كمتغير {{ CURRENCY }} داخل كل القوالب تلقائياً"""
    return {'CURRENCY': app.config['CURRENCY_SYMBOL']}


# ----------------------------------------------------------------------
# دوال مساعدة
# ----------------------------------------------------------------------
def admin_required(f):
    """ديكوريتور: يسمح فقط للمدير بالدخول"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(403)
        return f(*args, **kwargs)
    return decorated_function


def get_cart():
    """إرجاع سلة المشتريات المخزنة في الجلسة (session)"""
    return session.setdefault('cart', {})  # {product_id_str: quantity}


def calculate_cart_details():
    """حساب تفاصيل السلة: المنتجات، الكمية، السعر الإجمالي"""
    cart = get_cart()
    items = []
    total = 0
    for product_id_str, quantity in cart.items():
        product = Product.query.get(int(product_id_str))
        if product:
            subtotal = product.price * quantity
            total += subtotal
            items.append({
                'product': product,
                'quantity': quantity,
                'subtotal': subtotal
            })
    return items, total


# ----------------------------------------------------------------------
# المسارات العامة (Routes)
# ----------------------------------------------------------------------
@app.route('/')
def index():
    """الصفحة الرئيسية: عرض المنتجات المميزة والتصنيفات"""
    query = request.args.get('q', '').strip()
    category_id = request.args.get('category', type=int)

    products_query = Product.query

    if query:
        products_query = products_query.filter(Product.name.ilike(f'%{query}%'))
    if category_id:
        products_query = products_query.filter_by(category_id=category_id)

    products = products_query.order_by(Product.created_at.desc()).all()
    categories = Category.query.order_by(Category.name).all()

    return render_template(
        'index.html',
        products=products,
        categories=categories,
        query=query,
        selected_category=category_id
    )


@app.route('/product/<int:product_id>')
def product_detail(product_id):
    """صفحة تفاصيل منتج / دواء معين"""
    product = Product.query.get_or_404(product_id)
    related = Product.query.filter(
        Product.category_id == product.category_id,
        Product.id != product.id
    ).limit(4).all()
    return render_template('product_detail.html', product=product, related=related)


# ---------------- السلة ----------------
@app.route('/cart')
def cart():
    items, total = calculate_cart_details()
    return render_template('cart.html', items=items, total=total)


@app.route('/cart/add/<int:product_id>', methods=['POST'])
def cart_add(product_id):
    product = Product.query.get_or_404(product_id)
    quantity = request.form.get('quantity', 1, type=int)

    if product.requires_prescription and not current_user.is_authenticated:
        flash('هذا المنتج يتطلب وصفة طبية، يرجى تسجيل الدخول أولاً', 'warning')
        return redirect(url_for('login'))

    cart = get_cart()
    product_id_str = str(product_id)
    cart[product_id_str] = cart.get(product_id_str, 0) + max(quantity, 1)
    session.modified = True

    flash(f'تمت إضافة "{product.name}" إلى السلة', 'success')
    return redirect(request.referrer or url_for('index'))


@app.route('/cart/update/<int:product_id>', methods=['POST'])
def cart_update(product_id):
    quantity = request.form.get('quantity', 1, type=int)
    cart = get_cart()
    product_id_str = str(product_id)

    if quantity <= 0:
        cart.pop(product_id_str, None)
    else:
        cart[product_id_str] = quantity

    session.modified = True
    return redirect(url_for('cart'))


@app.route('/cart/remove/<int:product_id>')
def cart_remove(product_id):
    cart = get_cart()
    cart.pop(str(product_id), None)
    session.modified = True
    flash('تم حذف المنتج من السلة', 'info')
    return redirect(url_for('cart'))


@app.route('/checkout', methods=['GET', 'POST'])
@login_required
def checkout():
    items, total = calculate_cart_details()

    if not items:
        flash('السلة فارغة', 'warning')
        return redirect(url_for('index'))

    if request.method == 'POST':
        address = request.form.get('address', '').strip()
        if not address:
            flash('يرجى إدخال عنوان التوصيل', 'danger')
            return render_template('checkout.html', items=items, total=total)

        # التحقق من توفر المخزون
        for entry in items:
            if entry['product'].stock < entry['quantity']:
                flash(f"الكمية غير متوفرة لمنتج: {entry['product'].name}", 'danger')
                return render_template('checkout.html', items=items, total=total)

        order = Order(user_id=current_user.id, total_price=total, address=address)
        db.session.add(order)
        db.session.flush()  # للحصول على order.id قبل الحفظ النهائي

        for entry in items:
            product = entry['product']
            product.stock -= entry['quantity']
            order_item = OrderItem(
                order_id=order.id,
                product_id=product.id,
                product_name=product.name,
                quantity=entry['quantity'],
                unit_price=product.price
            )
            db.session.add(order_item)

        db.session.commit()
        session['cart'] = {}
        session.modified = True

        flash('تم تأكيد طلبك بنجاح! رقم الطلب: #{}'.format(order.id), 'success')
        return redirect(url_for('order_confirmation', order_id=order.id))

    return render_template('checkout.html', items=items, total=total)


@app.route('/order/<int:order_id>/confirmation')
@login_required
def order_confirmation(order_id):
    order = Order.query.get_or_404(order_id)
    if order.user_id != current_user.id and not current_user.is_admin:
        abort(403)
    return render_template('order_confirmation.html', order=order)


@app.route('/my-orders')
@login_required
def my_orders():
    orders = Order.query.filter_by(user_id=current_user.id).order_by(Order.created_at.desc()).all()
    return render_template('my_orders.html', orders=orders)


# ---------------- المصادقة (تسجيل الدخول / إنشاء حساب) ----------------
@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        phone = request.form.get('phone', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if not full_name or not email or not password:
            flash('يرجى تعبئة جميع الحقول المطلوبة', 'danger')
        elif password != confirm_password:
            flash('كلمتا المرور غير متطابقتين', 'danger')
        elif len(password) < 6:
            flash('يجب أن تتكون كلمة المرور من 6 أحرف على الأقل', 'danger')
        elif User.query.filter_by(email=email).first():
            flash('البريد الإلكتروني مسجل بالفعل', 'danger')
        else:
            user = User(full_name=full_name, email=email, phone=phone)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash('تم إنشاء الحساب بنجاح، يمكنك تسجيل الدخول الآن', 'success')
            return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        user = User.query.filter_by(email=email).first()

        if user and user.check_password(password):
            login_user(user)
            flash(f'مرحباً بعودتك، {user.full_name}', 'success')
            next_page = request.args.get('next')
            return redirect(next_page or url_for('index'))
        else:
            flash('البريد الإلكتروني أو كلمة المرور غير صحيحة', 'danger')

    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('تم تسجيل الخروج بنجاح', 'info')
    return redirect(url_for('index'))


# ---------------- لوحة تحكم المدير ----------------
@app.route('/admin')
@login_required
@admin_required
def admin_dashboard():
    products_count = Product.query.count()
    orders_count = Order.query.count()
    users_count = User.query.count()
    low_stock = Product.query.filter(Product.stock <= 5).all()
    recent_orders = Order.query.order_by(Order.created_at.desc()).limit(10).all()

    return render_template(
        'admin/dashboard.html',
        products_count=products_count,
        orders_count=orders_count,
        users_count=users_count,
        low_stock=low_stock,
        recent_orders=recent_orders
    )


@app.route('/admin/products')
@login_required
@admin_required
def admin_products():
    products = Product.query.order_by(Product.id.desc()).all()
    return render_template('admin/products.html', products=products)


@app.route('/admin/products/add', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_add_product():
    categories = Category.query.order_by(Category.name).all()

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()
        price = request.form.get('price', type=float)
        stock = request.form.get('stock', type=int, default=0)
        image_url = request.form.get('image_url', '').strip()
        category_id = request.form.get('category_id', type=int)
        requires_prescription = bool(request.form.get('requires_prescription'))

        if not name or price is None:
            flash('يرجى تعبئة اسم المنتج والسعر', 'danger')
        else:
            product = Product(
                name=name,
                description=description,
                price=price,
                stock=stock or 0,
                image_url=image_url or None,
                category_id=category_id,
                requires_prescription=requires_prescription
            )
            db.session.add(product)
            db.session.commit()
            flash('تمت إضافة المنتج بنجاح', 'success')
            return redirect(url_for('admin_products'))

    return render_template('admin/product_form.html', categories=categories, product=None)


@app.route('/admin/products/<int:product_id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_edit_product(product_id):
    product = Product.query.get_or_404(product_id)
    categories = Category.query.order_by(Category.name).all()

    if request.method == 'POST':
        product.name = request.form.get('name', '').strip()
        product.description = request.form.get('description', '').strip()
        product.price = request.form.get('price', type=float)
        product.stock = request.form.get('stock', type=int, default=0)
        product.image_url = request.form.get('image_url', '').strip() or None
        product.category_id = request.form.get('category_id', type=int)
        product.requires_prescription = bool(request.form.get('requires_prescription'))

        db.session.commit()
        flash('تم تحديث المنتج بنجاح', 'success')
        return redirect(url_for('admin_products'))

    return render_template('admin/product_form.html', categories=categories, product=product)


@app.route('/admin/products/<int:product_id>/delete', methods=['POST'])
@login_required
@admin_required
def admin_delete_product(product_id):
    product = Product.query.get_or_404(product_id)
    db.session.delete(product)
    db.session.commit()
    flash('تم حذف المنتج', 'info')
    return redirect(url_for('admin_products'))


@app.route('/admin/categories', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_categories():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if name and not Category.query.filter_by(name=name).first():
            db.session.add(Category(name=name))
            db.session.commit()
            flash('تمت إضافة التصنيف', 'success')
        else:
            flash('اسم التصنيف مطلوب أو موجود مسبقاً', 'danger')
        return redirect(url_for('admin_categories'))

    categories = Category.query.order_by(Category.name).all()
    return render_template('admin/categories.html', categories=categories)


@app.route('/admin/orders')
@login_required
@admin_required
def admin_orders():
    orders = Order.query.order_by(Order.created_at.desc()).all()
    return render_template('admin/orders.html', orders=orders)


@app.route('/admin/orders/<int:order_id>/status', methods=['POST'])
@login_required
@admin_required
def admin_update_order_status(order_id):
    order = Order.query.get_or_404(order_id)
    new_status = request.form.get('status', '').strip()
    if new_status:
        order.status = new_status
        db.session.commit()
        flash('تم تحديث حالة الطلب', 'success')
    return redirect(url_for('admin_orders'))


# ----------------------------------------------------------------------
# معالجات الأخطاء
# ----------------------------------------------------------------------
@app.errorhandler(403)
def forbidden(e):
    return render_template('errors/403.html'), 403


@app.errorhandler(404)
def not_found(e):
    return render_template('errors/404.html'), 404


# ----------------------------------------------------------------------
# إعداد قاعدة البيانات وبيانات تجريبية
# ----------------------------------------------------------------------
def seed_data():
    """إضافة بيانات تجريبية عند أول تشغيل"""
    if Category.query.first():
        return  # البيانات موجودة مسبقاً

    categories = {
        'مسكنات': Category(name='مسكنات'),
        'فيتامينات ومكملات': Category(name='فيتامينات ومكملات'),
        'عناية بالبشرة': Category(name='عناية بالبشرة'),
        'أدوية البرد والإنفلونزا': Category(name='أدوية البرد والإنفلونزا'),
        'مستلزمات الأطفال': Category(name='مستلزمات الأطفال'),
    }
    for c in categories.values():
        db.session.add(c)
    db.session.flush()

    sample_products = [
        dict(name='باراسيتامول 500 مجم', description='مسكن للألم وخافض للحرارة، عبوة 20 قرص',
             price=8.50, stock=150, category=categories['مسكنات'], requires_prescription=False),
        dict(name='إيبوبروفين 400 مجم', description='مضاد للالتهاب ومسكن للألم، عبوة 24 قرص',
             price=12.00, stock=100, category=categories['مسكنات'], requires_prescription=False),
        dict(name='فيتامين سي 1000 مجم', description='مكمل غذائي لدعم المناعة، 30 قرص فوار',
             price=25.00, stock=80, category=categories['فيتامينات ومكملات'], requires_prescription=False),
        dict(name='فيتامين د3 1000 وحدة', description='مكمل غذائي لصحة العظام، 60 كبسولة',
             price=30.00, stock=60, category=categories['فيتامينات ومكملات'], requires_prescription=False),
        dict(name='كريم مرطب للبشرة الجافة', description='مرطب يومي مناسب للبشرة الحساسة، 200 مل',
             price=45.00, stock=40, category=categories['عناية بالبشرة'], requires_prescription=False),
        dict(name='واقي شمس SPF 50', description='حماية عالية من أشعة الشمس، 100 مل',
             price=55.00, stock=35, category=categories['عناية بالبشرة'], requires_prescription=False),
        dict(name='شراب مضاد للسعال', description='لعلاج السعال الجاف والمهيج، 120 مل',
             price=18.00, stock=70, category=categories['أدوية البرد والإنفلونزا'], requires_prescription=False),
        dict(name='أقراص استحلاب لالتهاب الحلق', description='لتخفيف التهاب الحلق، عبوة 24 قرص',
             price=14.00, stock=90, category=categories['أدوية البرد والإنفلونزا'], requires_prescription=False),
        dict(name='حليب أطفال صناعي', description='حليب مدعم للرضع من عمر 0-6 أشهر، 400 جرام',
             price=65.00, stock=50, category=categories['مستلزمات الأطفال'], requires_prescription=False),
        dict(name='مضاد حيوي أموكسيسيلين 500 مجم', description='يصرف بوصفة طبية فقط، عبوة 21 كبسولة',
             price=22.00, stock=45, category=categories['مسكنات'], requires_prescription=True),
    ]

    for p in sample_products:
        db.session.add(Product(
            name=p['name'], description=p['description'], price=p['price'],
            stock=p['stock'], category_id=p['category'].id,
            requires_prescription=p['requires_prescription']
        ))

    # حساب مدير افتراضي
    if not User.query.filter_by(email='admin@pharmacy.com').first():
        admin = User(full_name='مدير الصيدلية', email='admin@pharmacy.com', is_admin=True)
        admin.set_password('Admin@123')
        db.session.add(admin)

    db.session.commit()


def init_db():
    with app.app_context():
        db.create_all()
        seed_data()


# تُنفَّذ هذه السطر عند استيراد الملف أيضاً (مثلاً بواسطة gunicorn في الاستضافة)
# وليس فقط عند التشغيل المباشر بـ "python app.py"
init_db()


if __name__ == '__main__':
    debug_mode = os.environ.get('FLASK_DEBUG', '1') == '1'
    port = int(os.environ.get('PORT', 5000))
    app.run(debug=debug_mode, host='0.0.0.0', port=port)
