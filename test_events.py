from unittest import TestCase
from unittest.mock import Mock, call

from events import EventBus


class SampleEvent:
    pass


class DerivedEvent(SampleEvent):
    pass


class EventBusTests(TestCase):
    def setUp(self) -> None:
        self.bus = EventBus()

    def test_handlers_receive_the_event_in_registration_order(self) -> None:
        handlers = Mock()
        self.bus.subscribe(SampleEvent, handlers.first)
        self.bus.subscribe(SampleEvent, handlers.second)
        event = SampleEvent()

        self.bus.publish(event)

        self.assertEqual(handlers.mock_calls, [call.first(event), call.second(event)])

    def test_only_exact_event_type_matches(self) -> None:
        handler = Mock()
        self.bus.subscribe(SampleEvent, handler)

        self.bus.publish(DerivedEvent())

        handler.assert_not_called()

    def test_handler_failure_propagates_and_stops_dispatch(self) -> None:
        failure = RuntimeError("Handler failed")
        self.bus.subscribe(SampleEvent, Mock(side_effect=failure))
        next_handler = Mock()
        self.bus.subscribe(SampleEvent, next_handler)

        with self.assertRaises(RuntimeError) as raised:
            self.bus.publish(SampleEvent())

        self.assertIs(raised.exception, failure)
        next_handler.assert_not_called()
