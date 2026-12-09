package com.triples.rougether.domain.shop.policy;

import com.triples.rougether.domain.shared.CurrencyType;
import com.triples.rougether.domain.shop.entity.Item;

public final class EventItemEligibility {

    public static final String CHRISTMAS_THEME_CODE = "snowy_christmas_202611";

    private EventItemEligibility() {
    }

    public static boolean isChristmas(Item item) {
        return item.getTheme() != null && CHRISTMAS_THEME_CODE.equals(item.getTheme().getCode());
    }

    /** 다이아 판매가를 설정한 크리스마스 아이템은 상점에도 노출한다. */
    public static boolean isChristmasGachaOnly(Item item) {
        return isChristmas(item) && (item.getPurchaseCurrencyType() != CurrencyType.DIAMOND
                || item.getPriceAmount() == null || item.getPriceAmount() <= 0);
    }
}
