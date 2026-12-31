from django.db import models
from django.db.models.functions import Now


class Event(models.Model):
    """One line of the log. Lines are only added: PostgreSQL refuses to change or delete them."""

    account = models.UUIDField()
    version = models.PositiveIntegerField()  # 1, 2, 3 and so on inside one account
    kind = models.CharField(max_length=40)
    data = models.JSONField()
    happened_at = models.DateTimeField(db_default=Now())

    class Meta:
        # Two processes that both want to write number 7 cannot both succeed
        constraints = [models.UniqueConstraint(fields=["account", "version"], name="one_event_per_version")]

    def __str__(self) -> str:
        return f"{self.account} {self.version}: {self.kind} {self.data}"


class Outbox(models.Model):
    """Messages that wait for the queue, saved in the same transaction as the event they tell about."""

    account = models.UUIDField()
    subject = models.CharField(max_length=80)
    key = models.CharField(max_length=80)  # the queue drops a second message with the same key
    body = models.JSONField()

    def __str__(self) -> str:
        return f"{self.subject} {self.key}"


class Fault(models.Model):
    """The "break it" button of the page. It breaks the service for one account, other accounts go on."""

    account = models.UUIDField(primary_key=True)
    step = models.CharField(max_length=20)  # the command at which the service stops, or "now"
    moment = models.CharField(max_length=10)  # "before" or "after" the work of this step is saved
    broken_at = models.DateTimeField(null=True)  # empty while the step has not been reached
    knocks = models.PositiveIntegerField(default=0)  # how many times the queue came with a message in vain

    def __str__(self) -> str:
        return f"{self.account} {self.moment} {self.step}"
