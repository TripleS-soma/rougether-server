package com.triples.rougether.adminapi.catalog.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.Size;
import java.util.List;

public record SeasonalRoomSaleRequest(@NotEmpty @Size(max = 20) List<@NotBlank String> assetKeys) {
}
