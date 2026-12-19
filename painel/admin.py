from django.contrib import admin

from .models import Agenda


@admin.register(Agenda)
class AgendaAdmin(admin.ModelAdmin):
    """Só a agenda: o conteúdo (tarefas, procedimentos, rotinas) é cifrado e se edita pelo app, com a agenda aberta."""

    list_display = ("dono", "tipo", "memoria_compartilhada")
    exclude = ("senha_hash", "chave_salt", "chave_embrulhada")  # segredos: só o app mexe
    readonly_fields = ("falhas", "bloqueada_ate")
