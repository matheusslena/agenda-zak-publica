import django.db.models.deletion
from django.db import migrations, models


def fk(related):
    return models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name=related, to="painel.agenda")


class Migration(migrations.Migration):
    dependencies = [("painel", "0006_dados_agenda_trabalho")]
    operations = [
        migrations.AlterField(model_name="tarefa", name="agenda", field=fk("tarefas")),
        migrations.AlterField(model_name="playbook", name="agenda", field=fk("playbooks")),
        migrations.AlterField(model_name="regrarecorrente", name="agenda", field=fk("regras")),
    ]
