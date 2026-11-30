from datetime import date, datetime, time, timedelta

from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import (
    ASeries,
    Condition,
    CrewInCharge,
    Gender,
    InterTownRoute,
    InterTownRouteStation,
    LocalRoute,
    MaintenanceHistory,
    Passenger,
    Route,
    RouteType,
    SSeries,
    Station,
    Ticket,
    Train,
    TrainType,
    TripItinerary,
    TripSchedule,
)


class Command(BaseCommand):
    help = "Load the demo railway network, maintenance records, and a two-trip ticket."

    @transaction.atomic
    def handle(self, *args, **options):
        # prevent duplicate record insert
        ContentType.objects.select_for_update().get(app_label="core", model="station")

        today = timezone.localdate()
        service_date = today + timedelta(days=1)
        new_records = 0

        def seed(model_class, *, defaults=None, **lookup):
            """Find a matching row or insert one and count the insert.

            @param model_class Django model class to query.
            @param defaults Optional field values applied only during insertion.
            @param lookup Keyword fields used to find a matching row.
            @return The existing or newly inserted model instance.
            """
            record, created = model_class.objects.get_or_create(defaults=defaults, **lookup)
            nonlocal new_records
            new_records += created
            return record

        def create(model_class, **fields):
            """Insert one row and count it after the insert succeeds.

            Use this after checking for a match or when adding a row for a new parent.

            @param model_class Django model class to insert into.
            @param fields Keyword field values for the new row.
            @return The newly inserted model instance.
            """
            record = model_class.objects.create(**fields)
            nonlocal new_records
            new_records += 1
            return record

        # 1. Stations and crew
        station_names = [
            "Beaver's Dam",
            "Allies' Enclave",
            "The Wardrobe",
            "The Lamp Post",
            "Mr. Tumms",
            "Aslan's Camp",
            "Cauldron Pool",
            "Father Christmas",
            "Witch's Camp",
            "The Stone Table",
            "Dancing Lawn",
            "Cherry Tree",
            "Anvard",
        ]
        stations = {name: seed(Station, name=name) for name in station_names}
    
        # B. Ramoh cleaned 13 trains excellently
        crew = seed(CrewInCharge, first_name_initial="B.", last_name="Ramoh")

        # 2. Routes and station links
        def seed_route(origin_name, destination_name, route_type, minutes, fare):
            """Reuse a route by type and endpoints or insert a new route."""
            origin = stations[origin_name]
            destination = stations[destination_name]
            route = Route.objects.filter(
                type=route_type,
                start_station=origin,
                end_station=destination,
            ).first()
            if route is None:
                route = create(
                    Route,
                    type=route_type,
                    travel_time=minutes,
                    cost=fare,
                    start_station=origin,
                    end_station=destination,
                )
            return route

        local_links = [
            ("Beaver's Dam", "Allies' Enclave"),
            ("Allies' Enclave", "The Wardrobe"),
            ("The Wardrobe", "The Lamp Post"),
            ("The Lamp Post", "Beaver's Dam"),
        ]
        local_routes = []
        for origin, destination in local_links:
            route = seed_route(origin, destination, RouteType.LOCAL, 5, 2)
            local_route = seed(
                LocalRoute,
                route=route,
            )
            local_routes.append(local_route)

        # Two directions per pair of stations, with a demo departure in the listed direction.
        # (origin, destination, minutes, fare, train model code, departure time `time(h,m)`)
        inter_town_links = [
            ("Allies' Enclave", "Cauldron Pool", 127, 6, "A-9002", time(9, 41)),
            ("Cauldron Pool", "Cherry Tree", 390, 20, "A-9003", time(12)),
            ("Allies' Enclave", "Mr. Tumms", 45, 4, "A-9004", time(9)),
            ("Allies' Enclave", "Aslan's Camp", 85, 6, "A-9005", time(10)),
            ("Allies' Enclave", "Dancing Lawn", 95, 7, "A-9006", time(10, 30)),
            ("Cauldron Pool", "Father Christmas", 70, 5, "A-9007", time(12, 30)),
            ("Father Christmas", "Witch's Camp", 105, 8, "A-9008", time(13, 40)),
            ("Father Christmas", "Cherry Tree", 110, 8, "A-9009", time(14)),
            ("Witch's Camp", "The Stone Table", 80, 6, "A-9010", time(15, 30)),
            ("The Stone Table", "Dancing Lawn", 55, 4, "A-9011", time(16)),
            ("Dancing Lawn", "Anvard", 115, 9, "A-9012", time(17)),
        ]

        def seed_inter_town_route(route, reverse_route):
            inter_town_route = seed(
                InterTownRoute,
                route=route,
                defaults={"connected_route": reverse_route},
            )
            if inter_town_route.connected_route_id is None:
                inter_town_route.connected_route = reverse_route
                inter_town_route.save(update_fields=["connected_route"])
            elif inter_town_route.connected_route_id != reverse_route.pk:
                raise CommandError(
                    f"Inter-town route {route.pk} is already linked to route "
                    f"{inter_town_route.connected_route_id}."
                )
            for slot, station_id in enumerate((route.start_station_id, route.end_station_id)):
                seed(
                    InterTownRouteStation,
                    inter_town_route=inter_town_route,
                    station_slot=slot,
                    defaults={"station_id": station_id},
                )
            return inter_town_route

        inter_town_service = []
        for origin, destination, minutes, fare, model_code, departure in inter_town_links:
            route = seed_route(origin, destination, RouteType.INTER_TOWN, minutes, fare)
            reverse_route = seed_route(
                destination,
                origin,
                RouteType.INTER_TOWN,
                route.travel_time,
                route.cost,
            )
            if reverse_route.cost != route.cost or reverse_route.travel_time != route.travel_time:
                raise CommandError(
                    f"The routes between {origin} and {destination} must share a fare and travel time."
                )
            inter_town_route = seed_inter_town_route(route, reverse_route)
            seed_inter_town_route(reverse_route, route)
            inter_town_service.append((inter_town_route, model_code, departure))

        # 3. Train assignments and maintenance
        def seed_train(series, train_type, model_code, assigned_route):
            """Find or insert a train assignment and seed its cleaning record.

            @param series Django model class for the train series, ASeries or SSeries.
            @param train_type Matching A-series or S-series value from TrainType.
            @param model_code Train model code used to look up the assignment.
            @param assigned_route InterTownRoute or LocalRoute instance for the assignment.
            @return The Train instance linked to the assignment.
            """
            assignment = series.objects.select_related("train").filter(
                model=model_code,
                assigned_route=assigned_route,
            ).first()
            if assignment is None:
                train = create(Train, type=train_type, max_speed=120, number_of_seats=70)
                assignment = create(series, train=train, assigned_route=assigned_route, model=model_code)

            seed(
                MaintenanceHistory,
                train=assignment.train,
                crew=crew,
                tasks="Cleaning",
                defaults={"date": today, "condition": Condition.EXCELLENT},
            )
            return assignment.train

        # The S-series assignment points to the first segment of the loop.
        local_service = [
            ("S-393", time(8, 15)),
            ("S-394", time(8, 45)),
        ]
        local_trains = [
            (seed_train(SSeries, TrainType.S_SERIES, model_code, local_routes[0]), departure)
            for model_code, departure in local_service
        ]

        # 4. Schedule each local loop clockwise and one trip per inter-town link.
        first_train, first_departure = local_trains[0]
        first_trip = TripSchedule.objects.filter(
            train=first_train,
            route=local_routes[0].route,
            departure_time=first_departure,
        ).order_by("date", "pk").first()
        if first_trip is not None:
            service_date = first_trip.date

        def seed_trip(train, route, departure):
            """Seed a scheduled trip and calculate when the next leg can start.

            @param train Train instance assigned to the trip.
            @param route Base Route instance that supplies the travel time.
            @param departure Datetime containing the service date and departure time.
            @return The TripSchedule instance and its calculated arrival datetime.
            """
            arrival = departure + timedelta(minutes=route.travel_time)
            trip = seed(
                TripSchedule,
                train=train,
                route=route,
                date=departure.date(),
                departure_time=departure.time(),
                defaults={"arrival_time": arrival.time()},
            )
            return trip, arrival

        for train, departure_time in local_trains:
            departure = datetime.combine(service_date, departure_time)
            for segment in local_routes:
                _, departure = seed_trip(train, segment.route, departure)

        inter_town_trips = {}
        for route, model_code, departure_time in inter_town_service:
            train = seed_train(ASeries, TrainType.A_SERIES, model_code, route)
            trip, _ = seed_trip(train, route.route, datetime.combine(service_date, departure_time))
            inter_town_trips[model_code] = trip

        # 5. Keep one demo passenger and their ticket through Cauldron Pool.
        # Adam K. Grove who has two itenerary legs (same lang as project case)
        passenger = seed(
            Passenger,
            given_name="Adam",
            last_name="Grove",
            middle_initial="K.",
            birth_date=date(1972, 6, 1),
            defaults={"gender": Gender.MALE},
        )
        first_leg = inter_town_trips["A-9002"]
        second_leg = inter_town_trips["A-9003"]
        ticket = passenger.tickets.filter(
            itinerary__trip_schedule=first_leg,
        ).filter(itinerary__trip_schedule=second_leg).first()

        if ticket is None:
            ticket = create(Ticket, passenger=passenger, purchase_date=today, total_cost=26)
            itinerary_legs = [(first_leg, 6), (second_leg, 20)]
            for trip, fare in itinerary_legs:
                create(TripItinerary, ticket=ticket, trip_schedule=trip, historical_cost=fare)


        # debug terminal writeout
        self.stdout.write(f"Added {new_records} demo records. Ticket {ticket.pk} covers two inter-town trips.")
