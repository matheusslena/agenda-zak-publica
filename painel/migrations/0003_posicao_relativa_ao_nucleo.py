from django.db import migrations


def zerar_posicoes(apps, schema_editor):
    """As posições passaram a ser relativas ao núcleo; as antigas (em pixels da esquerda) não servem mais."""
    apps.get_model("painel", "Tarefa").objects.update(pos_x=None, pos_y=None)


class Migration(migrations.Migration):
    dependencies = [("painel", "0002_posicao_cartao")]
    operations = [migrations.RunPython(zerar_posicoes, migrations.RunPython.noop)]
