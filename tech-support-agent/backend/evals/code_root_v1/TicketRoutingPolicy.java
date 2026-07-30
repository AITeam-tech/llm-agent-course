package com.example.support;

public final class TicketRoutingPolicy {
    enum RoutingPriority { HIGH, NORMAL }

    String choose(RoutingPriority priority) {
        return priority == RoutingPriority.HIGH
            ? "priority-assignment" : "standard-assignment";
    }
}
