import django.db.models.deletion
from django.db import migrations, models


def fk():
    return models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="painel.agenda")


class Migration(migrations.Migration):
    dependencies = [("painel", "0009_dados_agenda_pendencia_historico")]
    operations = [
        migrations.AlterField(model_name="pendencia", name="agenda", field=fk()),
        migrations.AlterField(model_name="historicostatus", name="agenda", field=fk()),
    ]
