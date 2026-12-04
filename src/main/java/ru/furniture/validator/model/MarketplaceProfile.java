package ru.furniture.validator.model;

import java.time.LocalDate;
import java.util.Comparator;
import java.util.List;
import java.util.Objects;
import java.util.Optional;

/** Площадка (таблица marketplace_profiles) со списком редакций требований. */
public record MarketplaceProfile(String code, String name, boolean active, List<ProfileRevision> revisions) {

    public MarketplaceProfile {
        revisions = revisions == null ? List.of() : List.copyOf(revisions);
    }

    /** Редакция с наибольшим номером, по которой выполняется проверка. */
    public ProfileRevision currentRevision() {
        return revisions.stream()
                .max(Comparator.comparingInt(ProfileRevision::revisionNo))
                .orElseThrow(() -> new IllegalStateException("У площадки '" + code + "' нет редакций требований"));
    }

    /**
     * Редакция, действующая на дату: пусто, если площадка неактивна или ни одна редакция
     * не действует на эту дату; иначе действующая редакция с наибольшим номером.
     */
    public Optional<ProfileRevision> activeRevisionOn(LocalDate date) {
        Objects.requireNonNull(date, "date");
        if (!active) {
            return Optional.empty();
        }
        return revisions.stream()
                .filter(revision -> revision.isEffectiveOn(date))
                .max(Comparator.comparingInt(ProfileRevision::revisionNo));
    }
}
