from django.db import migrations


CATALOG = {
    "Языки программирования": [
        ("python", "Python"), ("cpp", "C++"), ("c", "C"), ("java", "Java"), ("csharp", "C#"), ("go", "Go"),
    ],
    "Веб-разработка": [
        ("frontend", "Фронтенд"), ("backend", "Бэкенд"), ("javascript", "JavaScript"),
        ("typescript", "TypeScript"), ("react", "React"), ("django", "Django"),
    ],
    "Данные и базы": [
        ("sql", "SQL"), ("postgresql", "PostgreSQL"), ("pandas", "pandas"),
        ("data-analysis", "Анализ данных"), ("statistics", "Статистика"), ("data-viz", "Визуализация данных"),
    ],
    "Машинное обучение": [
        ("ml", "ML"), ("pytorch", "PyTorch"), ("sklearn", "scikit-learn"),
        ("cv", "Компьютерное зрение"), ("nlp", "Обработка естественного языка"), ("neural-nets", "Нейронные сети"),
    ],
    "Инструменты разработки": [
        ("git", "Git"), ("linux", "Linux"), ("docker", "Docker"),
        ("ci-cd", "CI/CD"), ("testing", "Автотесты"), ("rest", "REST API"),
    ],
    "Математика и моделирование": [
        ("algorithms", "Алгоритмы"), ("modeling", "Математическое моделирование"), ("numerical", "Численные методы"),
        ("optimization", "Оптимизация"), ("matlab", "MATLAB"), ("parallel", "Параллельные вычисления"),
    ],
    "Инженерия и электроника": [
        ("electronics", "Электроника"), ("arduino", "Arduino"), ("stm32", "STM32"),
        ("pcb", "Проектирование печатных плат"), ("cad", "САПР"), ("signals", "Обработка сигналов"),
    ],
    "Дизайн и цифровые продукты": [
        ("design", "Дизайн"), ("figma", "Figma"), ("ux", "UX-исследования"),
        ("prototyping", "Прототипирование"), ("3d", "3D-моделирование"), ("unity", "Unity"),
    ],
}


def populate(apps, schema_editor):
    skills = apps.get_model("club", "Skill").objects.using(schema_editor.connection.alias)
    for category, entries in CATALOG.items():
        for slug, name in entries:
            skill, created = skills.get_or_create(slug=slug, defaults={"name": name, "category": category})
            if not created:
                skills.filter(pk=skill.pk).update(category=category)


class Migration(migrations.Migration):
    dependencies = [("club", "0004_recruiting")]
    operations = [migrations.RunPython(populate, migrations.RunPython.noop)]
