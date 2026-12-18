# frozen_string_literal: true

require 'json'

RSpec.describe 'Kung Fu Panda Quotes' do
  let(:sample_quote) do
    JSON.parse(File.read(File.expand_path('../api/random-quote-all.json', __dir__)))
  end

  let(:quotes) do
    JSON.parse(File.read(File.expand_path('../quotes.json', __dir__)))
  end

  let(:mocks) do
    Dir[File.expand_path('../api/random-quote-*.json', __dir__)].each_with_object({}) do |path, acc|
      theme = File.basename(path).delete_prefix('random-quote-').delete_suffix('.json')
      acc[%r{\Ahttps://api\.trmnl\.us/kfp/v1/quote\?theme=#{Regexp.escape(theme)}(?:&|\z)}] = {
        json: JSON.parse(File.read(path))
      }
    end
  end

  let(:custom_fields) do
    {
      'theme' => 'all'
    }
  end

  it_behaves_like 'a publishable recipe'

  context 'with sample quote' do
    %w[full half_horizontal half_vertical quadrant].each do |view|
      it "renders the #{view} view without overflow or problems" do
        screen = trmnl.render(view:, mocks:, custom_fields:)
        expect(screen).to have_text(sample_quote['author'])
        expect(screen).to have_no_overflow
        expect(screen).to have_no_problems
      end
    end

    it 'renders cleanly at large text scale without overflow' do
      screen = trmnl.render(view: 'full', text_scale: 'large', mocks:, custom_fields:)
      expect(screen).to have_text(sample_quote['author'])
      expect(screen).to have_no_overflow
      expect(screen).to have_no_problems
    end

    context 'with longest quote across devices and orientations' do
      let(:longest_quote) { quotes.max_by { |q| q['text'].length } }
      let(:normalized_text) { longest_quote['text'].gsub(/\s+/, ' ') }
      let(:worst_case_mocks) do
        {
          %r{\Ahttps://api\.trmnl\.us/kfp/v1/quote\?theme=all(?:&|\z)} => {
            json: longest_quote
          }
        }
      end

      %w[amazon_kindle_2024 og_png v2].each do |device|
        %w[landscape portrait].each do |orientation|
          %w[full half_horizontal half_vertical quadrant].each do |view|
            it "renders full text without truncation on #{device} (#{orientation}, #{view})" do
              screen = trmnl.render(
                view:,
                device:,
                orientation:,
                mocks: worst_case_mocks,
                custom_fields:
              )
              expect(screen.text.gsub(/\s+/, ' ')).to include(normalized_text)
              expect(screen).to have_no_cut_text
              expect(screen).to have_no_overflow
              expect(screen).to have_no_problems
            end
          end
        end
      end
    end

    context 'across all four Kung Fu Panda movies on OG and TRMNL X' do
      [
        { movie: 'Kung Fu Panda', author: 'Master Oogway', theme: 'Wisdom' },
        { movie: 'Kung Fu Panda 2', author: 'Po', theme: 'Identity' },
        { movie: 'Kung Fu Panda 3', author: 'Po', theme: 'Growth' },
        { movie: 'Kung Fu Panda 4', author: 'Po', theme: 'Confidence' }
      ].each do |variant|
        %w[og_png v2].each do |device|
          %w[full half_horizontal half_vertical quadrant].each do |view|
            it "renders #{variant[:movie]} on #{device} (#{view})" do
              variant_mocks = {
                %r{\Ahttps://api\.trmnl\.us/kfp/v1/quote\?theme=all(?:&|\z)} => {
                  json: sample_quote.merge(
                    'movie' => variant[:movie],
                    'author' => variant[:author],
                    'theme' => variant[:theme]
                  )
                }
              }
              screen = trmnl.render(view:, device:, mocks: variant_mocks, custom_fields:)
              expect(screen).to have_text(variant[:author])
              expect(screen).to have_no_cut_text
              expect(screen).to have_no_overflow
              expect(screen).to have_no_problems
            end
          end
        end
      end
    end
  end
end
