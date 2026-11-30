PRODUCTS = (
    {"namespace": "", "name": "МАИ Кореша", "home": "home", "logo": "koresha-logo.png"},
    {"namespace": "projects", "name": "МАИ Projects", "home": "projects:index", "logo": "projects-logo.png"},
)


def product_switcher(request):
    namespace = getattr(request.resolver_match, "namespace", "")
    active = next((product for product in PRODUCTS if product["namespace"] == namespace), PRODUCTS[0])
    return {"products": PRODUCTS, "active_product": active}
