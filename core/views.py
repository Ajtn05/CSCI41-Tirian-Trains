from django.shortcuts import render
from django.views.generic import DetailView, TemplateView
from datetime import date

from .models import Route, Train, Station, MaintenanceHistory, TripSchedule, Ticket, RouteType, LocalRoute, InterTownRoute, TripItinerary

from django.db import connection

# print the sql query used to obtain the queryset to the console 
def get_sql(queryset):
    sql, params = queryset.query.sql_with_params()
    cursor = connection.cursor()
    print(cursor.mogrify(sql, params))

def home(request):
    return render(request, "core/home.html")

def listRouteView(request):
    data = Route.objects.all()
    get_sql(data)
    context = {"routes" : data}
    return render(request, "core/route_list.html", context)

def listTrainView(request):
    data = Train.objects.all()
    get_sql(data)
    context = {"trains" : data}
    return render(request, "core/train_list.html", context)

def listScheduleView(request):
    data = TripSchedule.objects.all()
    get_sql(data)
    fields = ["train_id", "date", "origin", "destination", "departure_time", "arrival_time", "duration", "cost"]
    for i in range(len(fields)):
        input = request.GET.get(fields[i])
        if input:
            match fields[i]:
                case "train_id":
                    data = data.filter(train__id=input)
                case "date":
                    data = data.filter(date=input)
                case "origin":
                    data = data.filter(route__start_station__name__icontains=input)
                case "destination":
                    data = data.filter(route__end_station__name__icontains=input)
                case "departure_time":
                    data = data.filter(departure_time=input)
                case "arrival_time":
                    data = data.filter(arrival_time=input)
                case "duration":
                    data = data.filter(route__travel_time=input)
                case "cost":
                    data = data.filter(route__cost=input)
    get_sql(data)
    context = {"schedules" : data}
    return render(request, "core/schedule_list.html", context)

def listTicketView(request):
    data = Ticket.objects.all()
    get_sql(data)
    fields = ["customer_id", "last_name", "given_name", "birth_date", "gender"]
    for i in range(len(fields)):
        input = request.GET.get(fields[i])
        if input:
            match fields[i]:
                case "customer_id":
                    data = data.filter(passenger__id=input)
                case "last_name":
                    data = data.filter(passenger__last_name__icontains=input)
                case "given_name":
                    data = data.filter(passenger__given_name__icontains=input)
                case "birth_date":
                    data = data.filter(passenger__birth_date=input)
                case "gender":
                    data = data.filter(passenger__gender=input)
    get_sql(data)
    context = {"tickets" : data}
    return render(request, "core/ticket_list.html", context)

class RouteDetailView(TemplateView):
    model = Route
    template_name = "core/route_detail.html"
    context_object_name = "routes"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["routes"] = Route.objects.all()
        context["stations"] = Station.objects.all()
        return context

class TrainDetailView(TemplateView):
    model = Train
    template_name = "core/train_detail.html"
    context_object_name = "trains"

    def get_context_data(self, **kwargs):
            context = super().get_context_data(**kwargs)
            context["trains"] = Train.objects.all()
            context["records"] = MaintenanceHistory.objects.all()
            return context

class ScheduleDetailView(DetailView):
    model = TripSchedule
    template_name = "core/schedule_detail.html"
    context_object_name = "schedule"
    pk_url_kwarg = "id"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        route = self.object.route
        if route.type == RouteType.LOCAL:
            context['route'] = LocalRoute.objects.filter(route=route).first()
        else:
            context['route'] = InterTownRoute.objects.filter(route=route).first()
        return context
    

class TicketDetailView(DetailView):
    model = Ticket
    template_name = "core/ticket_detail.html"
    context_object_name = "ticket"
    pk_url_kwarg = "id"

    def get_context_data(self, **kwargs):
            context = super().get_context_data(**kwargs)
            context["passenger"] = self.object.passenger
            context["trip_itenerary"] = TripItinerary.objects.filter(ticket=self.object)
            get_sql(context["trip_itenerary"])
            context["schedules"] = []
            for i in context["trip_itenerary"]:
                context["schedules"].append(TripSchedule.objects.filter(id=i.trip_schedule.id).first)
            return context

def buy_ticket(request):
    schedules = TripSchedule.objects.all()
    get_sql(schedules)
    user = None
    if request.method == "POST":
        selected_schedules_ids = request.POST.getlist("schedules")
        if request.user.is_authenticated:
            user = request.user.passenger
        ticket = Ticket.objects.create(
            passenger=user,
            purchase_date=date.today()
        )
        selected_schedules = TripSchedule.objects.filter(id__in=selected_schedules_ids)
        total_cost = 0
        for sched in selected_schedules:
            TripItinerary.objects.create(
                ticket=ticket,
                trip_schedule=sched,
                historical_cost=sched.route.cost
            )
            total_cost += sched.route.cost
        Ticket.objects.filter(id=ticket.id).update(total_cost=total_cost)

    return render(request, 'core/ticket_form.html', {"schedules": schedules})
